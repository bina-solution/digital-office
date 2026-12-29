"""A label the product wrote is read in the DGO's language, and a label a person named is not touched (DGO-3868).

    python3 -m pytest apps/mail/mailapi/test_label_language.py   (no network, no stack, no /data)
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import label_language  # noqa: E402
import options  # noqa: E402
import organizer_seed  # noqa: E402


class Mailbox:
    """The IMAP calls the label paths make: which messages carry which keyword."""

    def __init__(self, tagged=(), down=False):
        self.tagged, self.down, self.removed = dict(tagged), down, []

    def noop(self):
        return 0

    def select_folder(self, *_a, **_k):
        if self.down:
            raise OSError("the mailbox does not answer")
        return {}

    def folder_exists(self, _n):
        return False

    def search(self, crit):
        return self.tagged.get(crit[1], [])

    def remove_flags(self, uids, flags):
        self.removed += flags


@pytest.fixture()
def office(tmp_path, monkeypatch):
    """A mailbox whose labels were written in Hebrew, INDOX's among them, and one a person named."""
    import local_app as L
    monkeypatch.setattr(organizer_seed, "FIXTURE_PATH", os.path.join(HERE, "fixtures", "tag_rules.json"))
    monkeypatch.setattr(options, "DEFAULTS_PATH", str(tmp_path / "organizer-defaults.json"))
    monkeypatch.setenv("DGO_REGISTRY_DIR", str(tmp_path))
    monkeypatch.delenv("OFFICE_LOCALE_FILE", raising=False)
    monkeypatch.setattr(label_language, "_cache", {"key": None, "view": ({}, frozenset())})
    clock = [1_700_000_000]

    def set_(lang, *apps, rules=True):
        """The DGO's language and apps, and (`rules`) an organizer that speaks that language."""
        (tmp_path / "locale.json").write_text(json.dumps({"active": lang}), encoding="utf-8")
        (tmp_path / "office.apps.json").write_text(json.dumps({"apps": [{"app": a} for a in apps]}), encoding="utf-8")
        if rules:
            (tmp_path / "organizer-defaults.json").unlink(missing_ok=True)
            organizer_seed.seed_if_missing()
        for f in ("locale.json", "office.apps.json", "organizer-defaults.json"):     # two writes in one clock tick
            clock[0] += 1
            os.utime(tmp_path / f, (clock[0], clock[0]))
    set_("he", "mail")
    monkeypatch.setattr(L, "LABEL_REGISTRY_DIR", str(tmp_path / "labels"))
    be = L.LocalBackend("a@x", "pw", connection_id="cid-1")
    for name in ("מייל-פרסומת", "תוויות-טופל", "אוטומציה-שמירת-מסמכים-טופל", "חשבונית-מס-נשמרה-אוטומציה",
                 "לקוחות של דנה"):
        L._reg_label(be.reg_path, name)
    be._client = Mailbox()
    return L, be, set_


def shown(L, be):
    return [n for n in be.labels_list()["labels"] if n not in L.SYSTEM]


def test_english_dgo_reads_its_seeded_labels_in_english(office):
    L, be, set_ = office
    L._reg_label(be.reg_path, "promotional-mail")            # the English twin, stamped since the switch
    before = open(be.reg_path, encoding="utf-8").read()
    set_("en", "mail")
    assert shown(L, be) == ["labels-processed", "promotional-mail", "לקוחות של דנה"]     # hers stays hers
    flags = [L._atom("מייל-פרסומת"), L._atom("promotional-mail"), b"\\Seen"]
    assert L._decode_atoms(be.reg_path, flags) == ["promotional-mail"], "one label, once"
    assert open(be.reg_path, encoding="utf-8").read() == before, "nothing in the mailbox's registry is rewritten"
    set_("he", "mail")
    assert shown(L, be) == ["לקוחות של דנה", "מייל-פרסומת", "תוויות-טופל"], "and back"


def test_the_engines_cursor_does_not_start_again(office):
    L, be, set_ = office
    L._reg_label(be.reg_path, "labels-processed")
    set_("en", "mail")
    both = {L._atom("תוויות-טופל"), L._atom("labels-processed")}
    assert set(L._resolve_atoms(be.reg_path, "labels-processed")) == both
    assert set(L._resolve_atoms(be.reg_path, "תוויות-טופל")) == both, "a pass begun before the switch"
    assert L._query_to_criteria(be.reg_path, '-label:"labels-processed"')[0].count("UNKEYWORD") == 2
    set_("en", "mail", "indox")
    assert set(L._resolve_atoms(be.reg_path, "labels-processed")) == both, "INDOX installed after the switch"


def test_a_name_the_rules_speak_is_read_as_it_is(office):
    """An English DGO whose organizer still speaks Hebrew: a rule compares the name with what a message carries."""
    L, be, set_ = office
    set_("en", "mail", rules=False)
    before = options.get_defaults()
    assert "מייל-פרסומת" in shown(L, be) and "תוויות-טופל" in shown(L, be)
    assert L._decode_atoms(be.reg_path, [L._atom("מייל-פרסומת")])[0] == "מייל-פרסומת"
    assert options.get_defaults() == before, "the rules are never rewritten by a read"


def test_indox_reads_its_own_labels_by_the_names_it_wrote(office):
    L, be, set_ = office
    set_("en", "mail", "indox")
    assert "אוטומציה-שמירת-מסמכים-טופל" in shown(L, be) and "promotional-mail" in shown(L, be)


def test_an_indox_label_is_listed_only_while_mail_carries_it(office):
    L, be, set_ = office
    be._client = Mailbox({L._atom("חשבונית-מס-נשמרה-אוטומציה"): [7]})
    set_("en", "mail")
    assert "automation-tax-invoice-saved" in shown(L, be) and "automation-documents-saved" not in shown(L, be)
    be._client = Mailbox(down=True)
    assert "automation-documents-saved" in shown(L, be), "a mailbox that does not answer never empties the list"


def test_taking_off_and_renaming_what_the_screen_shows(office):
    L, be, set_ = office
    set_("en", "mail")
    be.labels_remove({"uid": "1", "id": "1", "labels": ["promotional-mail"]})
    assert {L._atom("promotional-mail"), L._atom("מייל-פרסומת")} <= set(be._client.removed)
    be.labels_rename({"from": "promotional-mail", "to": "Ads"})
    assert "Ads" in shown(L, be) and "promotional-mail" not in shown(L, be)
    assert L._decode_atoms(be.reg_path, [L._atom("מייל-פרסומת")])[0] == "Ads"
