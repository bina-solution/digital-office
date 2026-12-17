#!/usr/bin/env python3
"""test_instance_change_signal — the instance list says when each secret last changed, and saying it is no grant
(DGO-3549, stbl-306).

    python3 platform-base/connections/test_instance_change_signal.py

A service that holds an instance's secret asks the list whether it moved, instead of reading the secret again on
a timer: the vault was asked 13.4 times a minute on the HP at rest (2026-12-16), each service guessing with its own
TTL. `GET /api/instances` carries `updated_at` (the creation time for a secret never written since); every write
of the secret moves it; reading the list leaves no grant in the log the release gate counts; the secret itself is
never in the list.

Hermetic: the vault lives in a temporary directory, and the caller is the drive service by both factors.
"""
import contextlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="changesignal-")   # never the real grant log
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


def grants():
    try:
        with open(app.broker.GRANT_LOG, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except OSError:
        return []


def main() -> int:
    app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="changesignal-vault-"), "vault.enc")
    iid = app.create_instance("google-oauth", "probe", {"refresh_token": "r" * 20}, "probe@example.com", iid="probe-1")
    clock = [1_800_000_000]
    real_time = app.time.time
    app.time.time = lambda: clock[0]
    try:
        with client() as c:
            row = lambda: next(i for i in c.get("/api/instances").get_json()["instances"] if i["id"] == iid)
            before = len(grants())
            first = row()
            check(first.get("updated_at") and int(first["updated_at"]) >= int(first.get("created_at") or 0),
                  "a new row carries updated_at from its creation (a row from before the stamp answers created_at)")
            check("secret" not in first and "r" * 20 not in json.dumps(first), "the list never carries the secret")
            row()
            check(len(grants()) == before, "reading the list is no grant (the gate counts grants)")
            clock[0] += 120
            r = c.put(f"/api/instances/{iid}/secret", data=json.dumps({"secret": {"access_token": "a1"}}),
                      content_type="application/json")
            check(r.status_code == 200, "the secret is written")
            moved = row()
            check(moved["updated_at"] == clock[0] and moved["updated_at"] != first["updated_at"],
                  "a write of the secret moves updated_at — what a holder asks before reading it again")
            check(moved["created_at"] == first["created_at"], "…and leaves created_at as it was")
            # the second reader: two writes in one second must still move it, or a holder that read between them
            # keeps the first secret for good
            for token in ("a2", "a3"):
                c.put(f"/api/instances/{iid}/secret", data=json.dumps({"secret": {"access_token": token}}),
                      content_type="application/json")
                check(row()["updated_at"] > moved["updated_at"], f"a second write in the same second moves it ({token})")
                moved = row()
            c.delete(f"/api/instances/{iid}")
            again = app.create_instance("google-oauth", "probe", {"refresh_token": "s" * 20}, "probe@example.com",
                                        iid="probe-1")
            check(row()["updated_at"] != moved["updated_at"] and again == iid,
                  "a row deleted and made again in the same second does not repeat its stamp")
    finally:
        app.time.time = real_time
    print(f"{'OK' if not FAILS else 'FAILED'}: {len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
