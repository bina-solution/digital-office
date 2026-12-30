"""test_signed_act — only an act the herd's phone SIGNED passes the link's refusal, for the apps' own verbs (DGO-4811).

On a temp checkout with a phone's key made here by openssl: a signed enable and move pass; the same without a signature,
by another key, for another office, changed on its way (body, path, verb), twice, late, by an office the herd does not
name in `manages_apps:`, or on a route that is not an app's verb is refused as every linked one is. The claim is
written here line by line, as apps/dgo-extend/core/join SignAct writes it (its own test holds the same words).
Run: python3 -m pytest platform-base/app-management/test_signed_act.py (Flask, PyYAML, openssl: the app's image).
"""
import base64
import hashlib
import importlib.util
import json
import pathlib
import subprocess
import sys
import time

import pytest

HERE = pathlib.Path(__file__).resolve().parent


def _load():
    spec = importlib.util.spec_from_file_location("appmgmt_act", HERE / "app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["appmgmt_act"] = mod
    spec.loader.exec_module(mod)
    return mod


app = _load()


class Key:
    def __init__(self, d, name):
        self.path = str(d / name)
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-outform", "DER", "-out", self.path], check=True)
        der = subprocess.run(["openssl", "pkey", "-inform", "DER", "-in", self.path, "-pubout", "-outform", "DER"],
                             check=True, capture_output=True).stdout
        self.public = base64.b64encode(der[-32:]).decode()

    def claim(self, path, body, sender="phone-1a", to="dell", method="POST", ts=None, nonce="ab" * 16):
        ts = str(int(time.time()) if ts is None else ts)
        msg = "\n".join(["dgo-act/1", sender, to, ts, nonce, method, path, hashlib.sha256(body).hexdigest()])
        m = self.path + ".msg"
        pathlib.Path(m).write_bytes(msg.encode())
        sig = subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", self.path, "-keyform", "DER", "-rawin", "-in", m],
                             check=True, capture_output=True).stdout
        return " ".join(["v1", sender, to, ts, nonce, base64.b64encode(sig).decode()])


@pytest.fixture
def herd(tmp_path, monkeypatch):
    phone, other = Key(tmp_path, "phone"), Key(tmp_path, "other")
    (tmp_path / "apps" / "computers").mkdir(parents=True)
    (tmp_path / "apps" / "computers" / "herd.yaml").write_text(f"""herd: Ours
offices:
  phone: {{aliases: [phone-1a], ed25519_public_key: '{phone.public}'}}
  old: {{aliases: [dell]}}
  hub: {{ed25519_public_key: '{other.public}'}}
manages_apps: [phone]
""", encoding="utf-8")
    (tmp_path / ".env").write_text("DGO_OFFICE_ID=dell\n", encoding="utf-8")
    monkeypatch.setattr(app, "REPO", str(tmp_path))
    for v in ("DGO_OFFICE_ID", "DGO_HERD"):
        monkeypatch.delenv(v, raising=False)
    app.signed_act._SEEN.clear()
    done = []
    monkeypatch.setattr(app, "_lifecycle", lambda aid, on, *a: (done.append((aid, on)), app.jsonify(ok=True))[1])
    monkeypatch.setattr(app, "_herd_held", lambda aid, asked: None)
    client = app.app.test_client()

    def ask(path, claim=None, body=b"{}", method="POST", kind="application/json"):
        head = {"X-DGO-Office": "hub", "Content-Type": kind}
        if claim:
            head["X-Herd-Act"] = claim
        return client.open(path, method=method, data=body, headers=head).status_code
    ask.phone, ask.other, ask.done, ask.root = phone, other, done, tmp_path
    return ask


ON = "/api/apps/azaria/enable"


def test_the_phones_signed_act_is_done(herd):
    assert herd(ON, herd.phone.claim(ON, b"{}")) == 200
    off = "/api/apps/azaria/disable"
    assert herd(off, herd.phone.claim(off, b"{}", nonce="cd" * 16)) == 200
    assert herd.done == [("azaria", True), ("azaria", False)]


def test_a_signed_move_passes_the_guard(herd):
    path, body = "/api/apps/nosuch/move", json.dumps({"to": "hub"}).encode()
    assert herd(path, body=body) == 403
    assert herd(path, herd.phone.claim(path, body), body) == 404      # past the guard: this checkout has no such app


def test_what_is_not_the_phones_own_act_is_refused(herd):
    p, now = herd.phone, time.time()
    bad = {
        "unsigned": None,
        "another key": herd.other.claim(ON, b"{}"),
        "the hub in its own name": herd.other.claim(ON, b"{}", sender="hub"),
        "an office the herd does not know": p.claim(ON, b"{}", sender="phone-2b"),
        "signed for another office": p.claim(ON, b"{}", to="hub"),
        "another body": p.claim(ON, b'{"anyway":true}'),
        "another app": p.claim("/api/apps/mail/enable", b"{}"),
        "another method": p.claim(ON, b"{}", method="PUT"),
        "late": p.claim(ON, b"{}", ts=now - 500),
        "early": p.claim(ON, b"{}", ts=now + 500),
        "not a claim": "v1 x",
    }
    assert {why: herd(ON, claim) for why, claim in bad.items()} == {why: 403 for why in bad}
    assert herd(ON + "?x=1", p.claim(ON, b"{}")) == 403
    assert herd.done == []


def test_an_act_is_done_once(herd):
    claim = herd.phone.claim(ON, b"{}")
    assert [herd(ON, claim), herd(ON, claim)] == [200, 403]


def test_an_act_is_not_done_again_after_a_restart(herd):
    claim = herd.phone.claim(ON, b"{}")
    assert herd(ON, claim) == 200
    app.signed_act._SEEN.clear()                       # what a restart forgets
    assert herd(ON, claim) == 403


def test_an_act_that_cannot_be_kept_as_done_is_refused(herd):
    (herd.root / "data" / "app-management" / "acts.json").mkdir(parents=True)
    assert herd(ON, herd.phone.claim(ON, b"{}")) == 403 and herd.done == []


def test_a_body_whose_type_was_changed_on_its_way_is_refused(herd):
    for kind in ("text/plain", "application/x-www-form-urlencoded", ""):   # read as {}: the signed fields would be lost
        assert herd(ON, herd.phone.claim(ON, b"{}"), kind=kind) == 403, kind


def test_a_bad_signature_does_not_use_up_the_nonce(herd):
    assert herd(ON, herd.other.claim(ON, b"{}")) == 403
    assert herd(ON, herd.phone.claim(ON, b"{}")) == 200


def test_the_offices_own_identity_doors_and_links_stay_its_own(herd):
    for path, method in (("/api/office", "PUT"), ("/api/network", "PUT"), ("/api/remote", "PUT"), ("/api/language", "POST"),
                         ("/api/reconcile", "POST"), ("/api/catalog/install", "POST")):
        assert herd(path, herd.phone.claim(path, b"{}", method=method), method=method) == 403, path


def test_taken_off_the_list_or_another_herd_it_is_refused(herd):
    f = herd.root / "apps" / "computers" / "herd.yaml"
    f.write_text(f.read_text().replace("manages_apps: [phone]", "manages_apps: []"))
    assert herd(ON, herd.phone.claim(ON, b"{}")) == 403
    f.write_text(f.read_text().replace("manages_apps: []", "manages_apps: [phone]"))
    (herd.root / ".env").write_text("DGO_OFFICE_ID=dell\nDGO_HERD=Theirs\n")
    assert herd(ON, herd.phone.claim(ON, b"{}", nonce="ef" * 16)) == 403
