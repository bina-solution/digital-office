#!/usr/bin/env python3
"""test_a11y_app — an app that did not answer its NAME in time is still the app; one that restarted is not (DGO-3982).

The HP, 2026-12-23 09:32–09:58Z, read from the tree's log: four questions answered «app» (the app not on the bus)
while the app's process stood as it had since the day before. libatspi gives a resident reader 0.8 s a call, and a
name that is not answered in it comes back EMPTY, with no error: `find_app` read «no app», the tree's server ended
itself, and the next one took 6–38 s to come up — four real messages refused «the tree was not here to read the box».
Checked against a fake desktop: who is found, by what, and who never is.

    python3 apps/bina-claude/desktop/test_a11y_app.py
"""
import importlib.machinery
import importlib.util
import sys
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

_loader = importlib.machinery.SourceFileLoader("a11y", str(Path(__file__).with_name("a11y")))
a11y = importlib.util.module_from_spec(importlib.util.spec_from_loader("a11y", _loader))
_loader.exec_module(a11y)

NAME = a11y.APP_NAME
GONE = 2 ** 32 - 1        # what libatspi gives for a connection the bus no longer knows: (guint) -1


class App:
    """An app on the bus: the name it answers NOW (empty: not answered in time) and the process the bus names for it."""

    def __init__(self, name, pid):
        self.name, self.pid, self.asked = name, pid, 0

    def get_name(self):
        return self.name

    def get_process_id(self):
        self.asked += 1
        if isinstance(self.pid, Exception):
            raise self.pid
        return self.pid


class Desktop:
    def __init__(self, *apps):
        self.apps = list(apps)

    def get_child_count(self):
        return len(self.apps)

    def get_child_at_index(self, i):
        return self.apps[i]


class Bus:
    """What `a11y.Atspi` is asked here: the desktop."""

    def __init__(self, desktop):
        self.desktop = desktop

    def get_desktop(self, i):
        return self.desktop


class FindApp(unittest.TestCase):
    def setUp(self):
        self.was = a11y.Atspi
        a11y._app_seen.clear()
        self.other = App("another-app", 111)
        self.app = App(NAME, 889674)
        self.desktop = Desktop(self.other, self.app)
        a11y.Atspi = Bus(self.desktop)

    def tearDown(self):
        a11y.Atspi = self.was
        a11y._app_seen.clear()

    def test_found_by_its_name_as_before(self):
        self.assertIs(a11y.find_app(), self.app)

    def test_no_app_by_that_name_and_none_seen_before_is_no_app(self):
        self.app.name = ""
        self.assertIsNone(a11y.find_app(), "never found by name in this process: nothing is kept to fall back on")
        self.assertEqual(self.other.asked, 0, "an app that answers another name is never asked of the bus")

    def test_a_name_not_answered_in_time_is_still_the_app_while_the_bus_names_its_process(self):
        self.assertIs(a11y.find_app(), self.app)
        self.app.name = ""                        # libatspi's 0.8 s over: EMPTY, no error
        self.assertIs(a11y.find_app(), self.app, "the bus still names process 889674 for its connection")
        self.app.name = NAME
        self.assertIs(a11y.find_app(), self.app)

    def test_a_desktop_that_lists_nothing_keeps_the_app_too(self):
        self.assertIs(a11y.find_app(), self.app)
        self.desktop.apps = []                    # the registry's own count not answered in time: 0, no error
        self.assertIs(a11y.find_app(), self.app)

    def test_an_app_that_is_gone_is_no_app(self):
        self.assertIs(a11y.find_app(), self.app)
        self.desktop.apps = [self.other]
        self.app.pid = GONE                       # its connection left the bus
        self.assertIsNone(a11y.find_app())

    def test_an_app_that_restarted_is_found_by_its_name_and_the_old_one_never_again(self):
        old = self.app
        self.assertIs(a11y.find_app(), old)
        new = App(NAME, 900001)
        self.desktop.apps = [self.other, new]
        old.pid = GONE
        self.assertIs(a11y.find_app(), new)
        new.name = ""
        self.assertIs(a11y.find_app(), new, "the one kept is the app found LAST by its name")
        self.assertIsNot(a11y.find_app(), old)

    def test_a_restarted_app_that_has_not_answered_its_name_yet_is_no_app(self):
        old = self.app
        self.assertIs(a11y.find_app(), old)
        self.desktop.apps = [self.other, App("", 900001)]
        old.pid = GONE
        self.assertIsNone(a11y.find_app(), "another connection is the app only by its name")

    def test_another_process_on_the_kept_connection_is_no_app(self):
        self.assertIs(a11y.find_app(), self.app)
        self.app.name, self.app.pid = "", 424242
        self.assertIsNone(a11y.find_app())

    def test_a_bus_that_did_not_name_the_process_when_it_was_found_keeps_nothing(self):
        for unsaid in (GONE, 0, -1, RuntimeError("no such call"), None, True, "889674"):
            a11y._app_seen.clear()
            self.app.name, self.app.pid = NAME, unsaid
            self.assertIs(a11y.find_app(), self.app)
            self.app.name = ""
            self.assertIsNone(a11y.find_app(), f"kept with no process named ({unsaid!r}): never the fallback")

    def test_a_bus_that_does_not_answer_later_is_no_app(self):
        self.assertIs(a11y.find_app(), self.app)
        self.app.name, self.app.pid = "", RuntimeError("the bus did not answer")
        self.assertIsNone(a11y.find_app())

    def test_another_name_asked_is_never_answered_with_the_kept_app(self):
        self.assertIs(a11y.find_app(), self.app)
        self.assertIsNone(a11y.find_app("some-other-name"))

    def test_a_larger_process_on_the_kept_connection_is_no_app_either(self):
        self.assertIs(a11y.find_app(), self.app)
        self.app.name, self.app.pid = "", 889674 + 1
        self.assertIsNone(a11y.find_app(), "the SAME process, not one near it")

    def test_an_app_that_answers_to_the_name_is_the_app_whatever_is_kept(self):
        old = self.app
        self.assertIs(a11y.find_app(), old)
        new = App(NAME, 900001)
        old.name = ""                             # the kept one still stands on the bus, slow
        self.desktop.apps = [self.other, old, new]
        self.assertIs(a11y.find_app(), new, "the desktop's list is read first: by name, never the kept one unasked")

    def test_a_desktop_that_could_not_be_read_keeps_the_app_or_fails_as_it_did(self):
        class Unread(Desktop):
            def get_child_at_index(self, i):
                raise RuntimeError("atspi_error: timeout from dbind")

        a11y.Atspi = Bus(Unread(self.other, self.app))
        with self.assertRaises(RuntimeError, msg="nothing kept: the failure as it was raised, never «no app»"):
            a11y.find_app()
        a11y.Atspi = Bus(self.desktop)
        self.assertIs(a11y.find_app(), self.app)
        a11y.Atspi = Bus(Unread(self.other, self.app))
        self.assertIs(a11y.find_app(), self.app, "kept, and the bus names its process")
        self.app.pid = GONE
        with self.assertRaises(RuntimeError):
            a11y.find_app()


class ReaderApp(unittest.TestCase):
    """What the tree's server asks (Reader._app): «app» ends the server, so a slow app must not read as one."""

    def setUp(self):
        self.was = a11y.Atspi
        a11y._app_seen.clear()
        self.app = App(NAME, 889674)
        self.desktop = Desktop(App("another-app", 111), self.app)
        a11y.Atspi = Bus(self.desktop)

    def tearDown(self):
        a11y.Atspi = self.was
        a11y._app_seen.clear()

    def test_a_slow_app_is_found_again_and_a_gone_one_is_app(self):
        r = a11y.Reader()
        self.assertIs(r.app, self.app)
        r.app, r.error = None, ""                 # as tree.forget() and a failed search leave it
        self.app.name = ""                        # its name not answered in time
        self.assertIs(r._app(), self.app)
        self.assertEqual(r.error, "", "never «app»: the server stays up")
        r.app = None
        self.app.pid = GONE                       # the app left the bus
        self.desktop.apps = self.desktop.apps[:1]
        self.assertIsNone(r._app())
        self.assertEqual(r.error, "app", "as before: the server ends, and the next one finds the new app")


class BusPid(unittest.TestCase):
    def test_what_counts_as_a_process(self):
        for pid, want in ((889674, 889674), (1, 1), (0, 0), (-1, 0), (GONE, 0), (2 ** 31, 0), (None, 0), (True, 0),
                          ("7", 0), (7.0, 0)):
            self.assertEqual(a11y.bus_pid(App(NAME, pid)), want, repr(pid))

    def test_an_ask_that_raises_is_no_process(self):
        self.assertEqual(a11y.bus_pid(App(NAME, RuntimeError("gone"))), 0)
        self.assertEqual(a11y.bus_pid(object()), 0, "no such call at all")


if __name__ == "__main__":
    unittest.main(verbosity=0)
