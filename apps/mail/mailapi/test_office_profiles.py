"""test_office_profiles — an office account's OWN mailbox, as mailapi keeps it (DGO-3561, context/dgo/office-accounts.md).

    python3 apps/mail/mailapi/test_office_profiles.py

What is asked of profiles.office_profile, with the vault, mailboxd and the IMAP door replaced by fakes in this
process: an account the declaration does not name gets its own mailbox at <sign-in name>@MAIL_DOMAIN, its password
minted into the vault; the next open finds that same mailbox by the account (its uid), never makes a second; a
mailbox a person removed is not made again; an address another mailbox, alias, profile, declared id or role holds is
refused and never handed over, and no other address is invented; a sign-in name that cannot be a local part is
refused; a mailbox made while the vault was away gets its connection on the next open; two first opens at once make
one mailbox; and the reconciler leaves an own mailbox alone. Standard library only, so it runs anywhere.
"""
import json
import os
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="mail-own-")
os.environ["MAIL_PROFILE_LEDGER_PATH"] = os.path.join(TMP, "engine-profiles.json")
os.environ["MAIL_DOMAIN"] = "office.test"
os.environ["MAIL_ALIASES_FILE"] = os.path.join(TMP, "postfix-virtual.cf")
os.environ["MAIL_ENGINE_PROFILES"] = json.dumps([{"id": "admin", "admin": True}, {"id": "hello"}])
os.environ["MAIL_OWN_READY_S"] = "0"


class FakeServer:
    """mailboxd and the connections vault, in memory: what exists, and every write asked of them."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.boxes, self.vault, self.calls, self.vault_up = {}, {}, [], True
        self.kept = set()                      # maildirs on disk, as mailboxd sees them

    # mailboxes (mailapi/mailboxes.py)
    def create(self, body):
        addr = body["address"]
        self.calls.append(("create", addr))
        time.sleep(0.05)                       # a write takes time: two first opens overlap inside it
        if addr in self.boxes:
            return {"error": "התיבה כבר קיימת", "address": addr}, 409
        if body.get("fresh_only") and addr in self.kept:
            return {"error": "לכתובת %s נשמר דואר של תיבה קודמת" % addr, "maildir_kept": True}, 409
        self.boxes[addr] = body["password"]
        self.kept.add(addr)
        return {"ok": True, "address": addr}, 201

    def set_password(self, addr, pw):
        self.calls.append(("set_password", addr))
        self.boxes[addr] = pw
        return {"ok": True}, 200

    def delete(self, addr):
        self.calls.append(("delete", addr))
        self.boxes.pop(addr, None)
        return {"ok": True, "maildir": "/var/mail/" + addr}, 200

    def listing(self):
        return {"available": True, "mailboxes": [{"address": a} for a in self.boxes]}, 200

    # connections_client
    def create_instance(self, protocol, label, secret, hint):
        if not self.vault_up:
            raise ConnectionsError("connections unreachable")
        iid = "%s-%d" % (protocol, len(self.vault) + 1)
        self.vault[iid] = {"id": iid, "protocol": protocol, "secret": secret}
        self.calls.append(("instance", iid))
        return {"id": iid}

    def list_instances(self, from_vault_only=True):
        return list(self.vault.values())

    def rename_instance(self, iid, label):
        if not self.vault_up or iid not in self.vault:
            return False
        self.vault[iid]["label"] = label
        self.calls.append(("rename", iid, label))
        return True

    def put_secret(self, iid, secret):
        self.vault[iid]["secret"] = secret
        return True

    def delete_instance(self, iid):
        self.vault.pop(iid, None)


class ConnectionsError(Exception):
    pass


SRV = FakeServer()
sys.modules["mailboxes"] = types.SimpleNamespace(create=SRV.create, set_password=SRV.set_password,
                                                 delete=SRV.delete, listing=SRV.listing)
sys.modules["connections_client"] = types.SimpleNamespace(
    ConnectionsError=ConnectionsError, create_instance=SRV.create_instance, list_instances=SRV.list_instances,
    put_secret=SRV.put_secret, delete_instance=SRV.delete_instance, active=lambda: None, select=lambda iid: None,
    default_id=lambda: None, rename_instance=SRV.rename_instance)
sys.modules["local_app"] = types.SimpleNamespace(USER="indox@office.test", PW="indox", IMAP_HOST="mailserver",
                                                 IMAP_PORT=143, IMAP_SSL=False)
sys.modules["adapters"] = types.SimpleNamespace(forget=lambda iid: None)

import profiles  # noqa: E402

profiles._imap_ok = lambda user, password: SRV.boxes.get(user) == password    # the IMAP door, as the fake has it

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def fresh():
    SRV.reset()
    for p in (os.environ["MAIL_PROFILE_LEDGER_PATH"], os.environ["MAIL_ALIASES_FILE"]):
        if os.path.exists(p):
            os.remove(p)


ACCOUNT = "dgo-own-" + "a" * 40
OTHER = "dgo-own-" + "b" * 40

# ── an undeclared account gets its own mailbox ───────────────────────────────────────────────────
fresh()
body, code = profiles.office_profile(ACCOUNT, "Dana", "דנה")
rec = profiles.ledger()["profiles"].get("dana") or {}
check(code == 201 and body.get("created") is True, "a first open makes the account's own mailbox (201)")
check(body.get("address") == "dana@office.test", "its address is <sign-in name>@MAIL_DOMAIN, lower-cased")
check(body.get("connection_id") and body["connection_id"] in SRV.vault, "its connection is a real vault instance")
check(SRV.vault.get(body.get("connection_id"), {}).get("secret") == {"username": "dana@office.test",
                                                                     "password": SRV.boxes.get("dana@office.test")},
      "the vault holds the mailbox's own minted password — the one the mail server has")
check(rec.get("office_account") == ACCOUNT and rec.get("source") == "office" and rec.get("admin") is False,
      "the ledger keys it by the office account, as `office`, never an admin")
check("password" not in json.dumps(profiles.ledger()), "the ledger holds no password")

# ── found again on the next visit ─────────────────────────────────────────────────────────────────
again, code2 = profiles.office_profile(ACCOUNT, "Dana", "דנה")
check(code2 == 200 and again.get("connection_id") == body.get("connection_id"),
      "the next open finds the same mailbox (200, the same connection)")
check([c for c in SRV.calls if c[0] == "create"] == [("create", "dana@office.test")],
      "…and makes nothing again")
renamed, code3 = profiles.office_profile(ACCOUNT, "dana2", "דנה")
check(code3 == 200 and renamed.get("address") == "dana@office.test",
      "an account is found by its uid, not by its name: a new name opens the same mailbox")

# ── a removed one is not restored ─────────────────────────────────────────────────────────────────
profiles.delete_profile("dana@office.test")
gone, code4 = profiles.office_profile(ACCOUNT, "Dana", "דנה")
check(code4 == 410 and gone.get("removed") is True, "a mailbox a person removed is not made again (410)")
check("dana@office.test" not in SRV.boxes and "dana" not in profiles.ledger()["profiles"],
      "…and nothing was made in its place")

# ── an address another holds is never handed over ─────────────────────────────────────────────────
fresh()
SRV.boxes["info@office.test"] = "theirs"                      # a mailbox the ledger does not know (made by hand)
with open(os.environ["MAIL_ALIASES_FILE"], "w", encoding="utf-8") as fh:
    fh.write("# aliases\nsales@office.test info@office.test\n")
for local, why in (("admin", "a declared profile"), ("hello", "a declared profile at another domain"),
                   ("info", "a mailbox on the server"), ("sales", "an alias"), ("postmaster", "a role address")):
    out, c = profiles.office_profile(OTHER, local, local)
    check(c == 409 and out.get("taken") is True, f"«{local}» ({why}) is refused as taken (409)")
check(SRV.boxes.get("info@office.test") == "theirs", "the taken mailbox's password is untouched")
check(not any(r.get("office_account") == OTHER for r in profiles.ledger()["profiles"].values()),
      "a refused account owns no mailbox, under no other address")
check(not [c for c in SRV.calls if c[0] == "create" and c[1] != "info@office.test"],
      "no other address was invented in place of a taken one")
for local in ("dana.", "-x", "", "דנה"):
    out, c = profiles.office_profile(OTHER, local, local)
    check(c == 400, f"a sign-in name {local!r} that cannot be a local part is refused (400)")
out, c = profiles.office_profile("dana", "dana", "dana")
check(c == 400, "an account id that is not the bridge's digest is refused (400)")

# ── made while the vault was away: finished on the next open ──────────────────────────────────────
fresh()
SRV.vault_up = False
out, c = profiles.office_profile(ACCOUNT, "dana", "דנה")
check(c == 503 and "dana@office.test" in SRV.boxes, "a vault that is away: the mailbox is made, the open says 503")
SRV.vault_up = True
out, c = profiles.office_profile(ACCOUNT, "dana", "דנה")
iid = out.get("connection_id")
check(c == 200 and iid in SRV.vault and SRV.vault[iid]["secret"]["password"] == SRV.boxes["dana@office.test"],
      "the next open gives it a connection, with a fresh password in the mailbox and the vault together")

# ── two first opens at once make one mailbox ──────────────────────────────────────────────────────
fresh()
answers = []
threads = [threading.Thread(target=lambda: answers.append(profiles.office_profile(OTHER, "noa", "נועה")))
           for _ in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check(len({a[0].get("connection_id") for a in answers}) == 1 and all(a[1] in (200, 201) for a in answers),
      "four parallel first opens all answer the same mailbox")
check([c for c in SRV.calls if c[0] == "create"] == [("create", "noa@office.test")], "…made once")

# ── the reconciler leaves an own mailbox alone ────────────────────────────────────────────────────
acts, _deferred = profiles.reconcile()
rec = profiles.ledger()["profiles"].get("noa") or {}
check(rec.get("office_account") == OTHER and "noa@office.test" in SRV.boxes and rec.get("instance_id") in SRV.vault,
      "a reconcile pass keeps the own mailbox, its connection and its account")
check(not [a for a in acts if "noa" in a], "…and says nothing about it")

# ── a profile name that changes (the office's language, DGO-3868) renames its vault row too ───────
_real_declared = profiles.declared
profiles.declared = lambda: [
    dict(p, display_name="Admin English") if p.get("id") == "admin" else p for p in _real_declared()]
profiles.reconcile()
_adm = profiles.ledger()["profiles"].get("admin") or {}
_adm_iid = _adm.get("instance_id")
check(_adm_iid and (SRV.vault.get(_adm_iid) or {}).get("label") == "Admin English"
      and ("rename", _adm_iid, "Admin English") in SRV.calls,
      "a renamed declared profile renames its vault row's label (credential and id untouched)")
profiles.declared = _real_declared

# ── a removed address is never made again for another account: its mail is still on disk ────────
profiles.delete_profile("noa@office.test")
out, c = profiles.office_profile(ACCOUNT, "noa", "נועה אחרת")
check(c == 409 and out.get("taken") is True and "noa@office.test" not in SRV.boxes,
      "another account with the removed mailbox's sign-in name is refused, not handed the kept mail")

# ── mail a removed mailbox left on disk, whoever removed it and whenever ──────────────────────────
SRV.kept.add("old@office.test")                         # removed by hand, or before this change: no ledger trace
out, c = profiles.office_profile("dgo-own-" + "d" * 40, "old", "old")
check(c == 409 and out.get("taken") is True and "נשמר דואר" in (out.get("error") or ""),
      "an address whose kept mail no ledger knows of is refused too — mailboxd sees the maildir")
check("old@office.test" not in SRV.boxes, "…and no mailbox is made on top of it")
fresh()
SRV.kept.add("info@office.test")
out, c = profiles.create_profile("info", "a-long-password", display_name="info")
check(c in (200, 201), "an admin's own act (the mailboxes screen) may still make an address back on its kept mail")

# ── no writer loses another's change ─────────────────────────────────────────────────────────────
fresh()
THIRD = "dgo-own-" + "c" * 40
boot = threading.Thread(target=profiles.reconcile)       # the boot pass makes the declared ones (slow writes)
boot.start()
time.sleep(0.01)
first = profiles.office_profile(THIRD, "lea", "לאה")
boot.join()
rec = profiles.ledger()["profiles"].get("lea") or {}
check(first[1] == 201 and rec.get("office_account") == THIRD,
      "a first open during the boot reconcile keeps its record (the pass does not write back an older copy)")
profiles.office_profile(ACCOUNT, "dana", "דנה")
remove = threading.Thread(target=profiles.delete_profile, args=("dana@office.test",))
make = threading.Thread(target=profiles.office_profile, args=(OTHER, "noa", "נועה"))
make.start()
remove.start()
make.join()
remove.join()
led = profiles.ledger()
check(ACCOUNT in (led.get("office_removed") or {}) and "dana" not in led["profiles"] and "noa" in led["profiles"],
      "a removal during another's first open: its tombstone and the other's mailbox both stay")

# ── one person's first open never holds up another's; the same person's second request waits for it ─
fresh()
profiles.office_profile(OTHER, "noa", "נועה")
profiles.OWN_READY_S = 2.0
real_ok = profiles._imap_ok
profiles._imap_ok = lambda user, password: user != "slow@office.test" and real_ok(user, password)
answers = {}
slow = threading.Thread(target=lambda: answers.__setitem__("slow", profiles.office_profile(THIRD, "slow", "s")))
slow.start()
time.sleep(0.2)
t0 = time.time()
quick = profiles.office_profile(OTHER, "noa", "נועה")
waited = time.time() - t0
again = profiles.office_profile(THIRD, "slow", "s")
slow.join()
profiles._imap_ok, profiles.OWN_READY_S = real_ok, 0
check(quick[1] == 200 and waited < 1.0,
      "another person's open answers at once (%.2f s) while a new mailbox waits for its first login" % waited)
check(again[1] == 200 and again[0].get("connection_id") == answers["slow"][0].get("connection_id"),
      "the same person's parallel request waits for that first open and gets the same mailbox")

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
