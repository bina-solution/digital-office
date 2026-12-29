#!/usr/bin/env python3
"""What `dgo traefik one-certificate` takes out of the edge's store, and that it puts it back (DGO-3523).

    python3 -m pytest platform-base/traefik/test_one_certificate.py -q
"""
import importlib.util
import json
import pathlib

spec = importlib.util.spec_from_file_location("one_certificate", pathlib.Path(__file__).resolve().parent / "one_certificate.py")
one = importlib.util.module_from_spec(spec)
spec.loader.exec_module(one)


def cert(main, *sans, left=80):
    return {"domain": {"main": main, "sans": list(sans)}, "certificate": "", "key": "k-" + main, "left": left}


def store(*wild):
    return {"wild": {"Account": {"a": 1}, "Certificates": list(wild)},
            "myresolver": {"Account": {"a": 2}, "Certificates": [
                cert("o.example"), cert("chat.o.example"), cert("Mail.o.example", left=-3), cert("chat.hp.console.o.example"),
                cert("a.o.example", "www.other.org"), cert("other.org"), cert("*.o.example")]}}


def mains(s):
    return [c["domain"]["main"] for c in s["myresolver"]["Certificates"]]


def left(c):
    return c["left"]


WILD = cert("*.o.example", "o.example")


def test_only_what_the_one_certificate_answers_for_is_taken_out():
    s = store(WILD)
    kept, out = one.split(s, left)
    assert [c["domain"]["main"] for c in out] == ["o.example", "chat.o.example", "Mail.o.example", "*.o.example"]
    # a name two labels down, a certificate that also holds another domain, and another domain: theirs stay
    assert mains(kept) == ["chat.hp.console.o.example", "a.o.example", "other.org"]
    assert kept["wild"] == s["wild"] and kept["myresolver"]["Account"] == {"a": 2} and len(mains(s)) == 7


def test_a_one_certificate_about_to_end_covers_nothing():
    for wild in (cert("*.o.example", "o.example", left=12), cert("*.x.example")):
        assert one.split(store(wild), left)[1] == []
    assert one.split({"myresolver": None}, left)[1] == [] and one.split({}, left)[1] == []


class Edge:
    """An edge that saves its store as it stops, as traefik does whenever it saves, and answers from what it read at start."""

    def __init__(self, f, theirs=(), late=None, answers=True, fails=()):
        self.f, self.theirs, self.late, self.answers, self.fails = f, list(theirs), late, answers, list(fails)
        self.did, self.memory = [], json.loads(f.read_text(encoding="utf-8"))

    def _do(self, what):
        self.did.append(what)
        if self.fails and self.fails[0] == what:
            self.fails.pop(0)
            raise OSError("no " + what)

    def stop(self):
        self._do("stop")
        if self.late:
            self.memory["myresolver"]["Certificates"].append(self.late)
            self.late = None
        self.f.write_text(json.dumps(self.memory), encoding="utf-8")

    def start(self):
        self._do("start")
        self.memory = json.loads(self.f.read_text(encoding="utf-8"))

    def readers(self):
        return self.theirs

    def served(self, name):
        if not self.answers:
            return None
        exact = [c for c in self.memory["myresolver"]["Certificates"] if name in one.names(c)]
        return one.names((exact or self.memory["wild"]["Certificates"])[0])


def _run(tmp_path, monkeypatch, *argv, wild=WILD, **kw):
    f = tmp_path / "acme.json"
    f.write_text(json.dumps(store(wild)), encoding="utf-8")
    f.chmod(0o600)
    monkeypatch.setattr(one, "STORE", f)
    edge, node = Edge(f, **kw), f.stat().st_ino
    code = one.main(list(argv), edge=edge, left=left, secs=0)
    assert f.stat().st_ino == node and f.stat().st_mode & 0o777 == 0o600      # the mail server mounts this very file
    return code, json.loads(f.read_text(encoding="utf-8")), edge, [p for p in tmp_path.iterdir() if ".bak-" in p.name]


def test_without_apply_nothing_changes(tmp_path, monkeypatch):
    code, now, edge, copies = _run(tmp_path, monkeypatch)
    assert code == 0 and edge.did == [] and copies == [] and now == store(WILD)


def test_apply_keeps_a_closed_copy_and_stops_the_edge_once(tmp_path, monkeypatch):
    code, now, edge, copies = _run(tmp_path, monkeypatch, "--apply")
    assert code == 0 and edge.did == ["stop", "start"] and mains(now) == ["chat.hp.console.o.example", "a.o.example", "other.org"]
    assert len(copies) == 1 and json.loads(copies[0].read_text(encoding="utf-8")) == store(WILD)
    assert copies[0].stat().st_mode & 0o777 == 0o600


def test_what_the_edge_saved_as_it_stopped_is_kept(tmp_path, monkeypatch):
    code, now, _, _ = _run(tmp_path, monkeypatch, "--apply", late=cert("new.other.org"))
    assert code == 0 and "new.other.org" in mains(now) and "chat.o.example" not in mains(now)


def test_the_mail_servers_own_certificate_stays(tmp_path, monkeypatch):
    code, now, _, _ = _run(tmp_path, monkeypatch, "--apply", theirs=["mail.o.example"])
    assert code == 0 and "Mail.o.example" in mains(now) and "chat.o.example" not in mains(now)


def test_an_address_that_does_not_get_it_puts_everything_back(tmp_path, monkeypatch):
    # the store says `*.`, and what is served does not
    monkeypatch.setattr(Edge, "served", lambda self, name: [name])
    code, now, edge, _ = _run(tmp_path, monkeypatch, "--apply")
    assert code == 1 and edge.did == ["stop", "start"] * 2
    assert sorted(mains(now)) == sorted(mains(store(WILD))) and now["wild"] == store(WILD)["wild"]


def test_an_edge_that_does_not_start_is_said_and_put_back(tmp_path, monkeypatch, capsys):
    code, now, edge, _ = _run(tmp_path, monkeypatch, "--apply", fails=["start"])
    assert code == 1 and edge.did == ["stop", "start"] * 2 and len(mains(now)) == 7
    assert "no start — put back" in capsys.readouterr().err


def test_an_edge_that_never_starts_again_says_which_copy_to_use(tmp_path, monkeypatch, capsys):
    code, _, _, copies = _run(tmp_path, monkeypatch, "--apply", fails=["start", "start"])
    said = capsys.readouterr().err
    assert code == 1 and "NOT put back" in said and copies[0].name in said and "Traceback" not in said


def test_an_edge_that_cannot_be_asked_from_here_is_left_alone(tmp_path, monkeypatch):
    code, now, edge, copies = _run(tmp_path, monkeypatch, "--apply", answers=False)
    assert code == 1 and edge.did == [] and copies == [] and now == store(WILD)


def test_an_address_is_asked_again_until_the_edge_is_up():
    answers = {"a.o": [None, [], ["*.o", "o"]], "b.o": [["*.o"]]}
    assert one.wrong(["a.o", "b.o"], lambda n: answers[n].pop(0), secs=5, pause=0) == []
    assert one.wrong(["c.o"], lambda n: ["c.o"], secs=0) == ["c.o"]
