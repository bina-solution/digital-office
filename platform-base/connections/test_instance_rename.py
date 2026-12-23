#!/usr/bin/env python3
"""test_instance_rename — an instance's label can be moved, and nothing else about it (DGO-3868).

    python3 platform-base/connections/test_instance_rename.py

An engine's declared names follow the office's language (chat, drive-host, drive-local, mail: display_name_en and
locale.json). A vault row made before the office switched still carries the old label — «תיקיית DGO» in an English
office. The rename is one field: the label. The id, the protocol, the account_hint and the secret stay what they
were, the secret is never re-minted, and the write is audited. Refused when relayed, like the secret routes.

Hermetic: the vault lives in a temporary directory, and the caller is the drive service by both factors.
"""
import contextlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="rename-")   # never the real grant log
import app  # noqa: E402

DRIVE = {"ok": True, "method": "container-id+ip", "service": "drive", "app": "drive",
         "container_name": "drive-1", "container_id": "d" * 64, "ip": "172.18.0.7", "project": "office"}
FAILS = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


@contextlib.contextmanager
def client():
    real = app.broker.caller
    app.broker.caller = lambda: dict(DRIVE)
    try:
        yield app.app.test_client()
    finally:
        app.broker.caller = real


def main() -> int:
    app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="rename-vault-"), "vault.enc")
    iid = app.create_instance("drive_host", "תיקיית DGO", {"drive": "dgo"}, "dgo", iid="drive_host-dgo")
    secret = dict(app._instances(app.vault_read())[iid]["secret"])
    stamp = app._instances(app.vault_read())[iid]["created_at"]
    with client() as c:
        r = c.patch(f"/api/instances/{iid}", data=json.dumps({"label": "DGO folder"}), content_type="application/json")
        check(r.status_code == 200 and r.get_json().get("changed") is True, "the label is written")
        rec = app._instances(app.vault_read())[iid]
        check(rec["label"] == "DGO folder", "…and the row now carries it")
        check(rec["secret"] == secret and rec["created_at"] == stamp and rec["protocol"] == "drive_host"
              and rec["account_hint"] == "dgo",
              "the id, protocol, account_hint, created_at and the secret are untouched")
        again = c.patch(f"/api/instances/{iid}", data=json.dumps({"label": "DGO folder"}),
                        content_type="application/json")
        check(again.status_code == 200 and again.get_json().get("changed") is False,
              "renaming to the same label changes nothing (a reconcile's no-op)")
        bad = c.patch(f"/api/instances/{iid}", data=json.dumps({"label": "  "}), content_type="application/json")
        check(bad.status_code == 400, "an empty label is refused")
        gone = c.patch("/api/instances/no-such-instance", data=json.dumps({"label": "x"}),
                       content_type="application/json")
        check(gone.status_code == 404, "an unknown instance is a 404")
        # relayed: a browser through the edge may not rename — same gate as the secret routes
        relayed = c.patch(f"/api/instances/{iid}", data=json.dumps({"label": "from the edge"}),
                          headers={"X-Forwarded-For": "93.184.216.4"}, content_type="application/json")
        check(relayed.status_code == 403 and app._instances(app.vault_read())[iid]["label"] == "DGO folder",
              "a relayed rename is refused and the label stays")
    audit = app._instances(app.vault_read())
    check(audit[iid]["label"] == "DGO folder", "the row kept the good label after the refusals")
    print(f"{'OK' if not FAILS else 'FAILED'}: {len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
