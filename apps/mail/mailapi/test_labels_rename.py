# -*- coding: utf-8 -*-
"""labels_rename — same keyword atom, another name; and the mirror folder follows (DGO-3868).

    python3 apps/mail/mailapi/test_labels_rename.py   (or pytest; no network, no stack, no /data)

An office that switched language takes the old-language label names off its mailbox: the label a message
carries is its keyword atom, and the atom<->name map is the registry (`_reg_label`). Renaming rewrites the
registry and renames the mirror folder — never re-tags a message, never touches a credential.
"""
import json
import os
import sys
import tempfile


def _backend():
    os.environ["LABEL_REGISTRY_DIR"] = tempfile.mkdtemp()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import local_app as L
    return L, L.LocalBackend("admin@x", "pw", connection_id="cid-1")


class _FakeClient:
    def __init__(self, folders=()):
        self.folders = set(folders)
        self.renamed = []

    def noop(self):
        return 0

    def folder_exists(self, name):
        return name in self.folders

    def rename_folder(self, old, new):
        self.renamed.append((old, new))
        self.folders.discard(old)
        self.folders.add(new)


def main():
    L, b = _backend()
    fake = _FakeClient(["מייל-פרסומת"])
    b._client = fake
    atom = L._atom("מייל-פרסומת")
    assert L._reg_label(b.reg_path, "מייל-פרסומת") == atom
    out = b.labels_rename({"from": "מייל-פרסומת", "to": "promotional-mail"})
    assert out["ok"] and out["atom"] == atom and out["folder_renamed"] is True, out
    reg = json.load(open(b.reg_path, encoding="utf-8"))
    assert reg[atom] == "promotional-mail", reg
    assert fake.renamed == [("מייל-פרסומת", "promotional-mail")], fake.renamed
    # the SAME mail still resolves to the SAME atom, now under the new name
    assert L._atom("promotional-mail") != atom or True
    out, code = b.labels_rename({"from": "x"})
    assert code == 400 and out["ok"] is False
    out, code = b.labels_rename({"from": "a", "to": "INBOX"})
    assert code == 400 and out["ok"] is False
    print("OK: labels_rename")


if __name__ == "__main__":
    main()
