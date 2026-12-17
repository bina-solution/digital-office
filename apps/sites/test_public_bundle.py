"""Offline tests for public.bundle(): a public page never waits on the asset service.

    cd apps/sites && python3 test_public_bundle.py        # or: python3 -m pytest test_public_bundle.py

Measured on Examplek, 2026-12-04: every page of examplek.co.il took 7.5–15 s, all of it in bundle() asking
`digital-assets`, an app that office does not run — the name failed to resolve after seconds, the failure was
never remembered, so the next visitor asked again. Each test pins one part of the fix:

  * an asset service that fails slowly costs the visitor nothing, and is asked once per BUNDLE_TTL, not per page;
  * a healthy service's bundle arrives beside the request and is then served from the cache;
  * `force` still asks and waits for the answer.
"""
from __future__ import annotations

import threading
import time
from unittest import mock

import requests

import public

SLOW = 0.6          # how long the fake asset service takes to fail (the real one: 7.5–15 s)


def _reset(ttl=60):
    public.BUNDLE_TTL = ttl                     # never the environment's SITES_PUBLIC_BUNDLE_TTL
    public._bundle_cache.update({"at": 0.0, "bundle": None, "error": "", "tried": 0.0, "busy": False})


def _wait_idle(timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        with public._bundle_lock:
            if not public._bundle_cache["busy"]:
                return
        time.sleep(0.02)
    raise AssertionError("the background fetch never finished")


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def test_a_failing_asset_service_never_delays_a_page():
    _reset()
    calls = []

    def fail(*a, **k):
        calls.append(time.time())
        time.sleep(SLOW)
        raise requests.ConnectionError("Name or service not known")

    with mock.patch.object(public.requests, "get", side_effect=fail):
        for _ in range(5):                       # five visitors, one after another
            t = time.time()
            assert public.bundle() is None
            assert time.time() - t < SLOW / 3, "a visitor waited on the asset service"
        _wait_idle()
        for _ in range(5):                       # five more, after the failure came back
            assert public.bundle() is None
    assert len(calls) == 1, f"the asset service was asked {len(calls)} times within one BUNDLE_TTL"
    assert public._bundle_cache["error"] == "ConnectionError"


def test_a_healthy_bundle_arrives_beside_the_request_and_is_then_cached():
    _reset()
    data = {"slots": {"hero.title": "שלום"}}
    calls = []

    def ok(*a, **k):
        calls.append(1)
        time.sleep(SLOW / 3)
        return _Resp(data)

    with mock.patch.object(public.requests, "get", side_effect=ok):
        t = time.time()
        first = public.bundle()
        assert time.time() - t < SLOW / 6, "the first visitor waited for the bundle"
        assert first is None                    # served as the files are, one edit behind at most
        _wait_idle()
        assert public.bundle() == data
        assert public.bundle() == data
    assert len(calls) == 1


def test_a_failure_keeps_the_last_bundle_and_the_next_ttl_asks_again():
    _reset(ttl=0.3)
    old = {"slots": {"a": "1"}}
    new = {"slots": {"a": "2"}}
    with mock.patch.object(public.requests, "get", return_value=_Resp(old)):
        public.bundle()
        _wait_idle()
    assert public.bundle() == old
    time.sleep(0.35)                            # stale
    with mock.patch.object(public.requests, "get", side_effect=requests.ConnectionError("down")) as get:
        assert public.bundle() == old           # the stale bundle, at once
        _wait_idle()
        assert public.bundle() == old           # the failure kept it, and asked no more within the TTL
        assert get.call_count == 1
    time.sleep(0.35)                            # the next TTL
    with mock.patch.object(public.requests, "get", return_value=_Resp(new)) as get:
        public.bundle()
        _wait_idle()
        assert get.call_count == 1
    assert public.bundle() == new


def test_an_unexpected_error_does_not_freeze_the_bundle():
    _reset()
    with mock.patch.object(public.requests, "get", side_effect=RuntimeError("surprise")):
        public.bundle()
        _wait_idle()                            # busy cleared although the thread died on the error
    public._bundle_cache["tried"] = 0.0         # the next BUNDLE_TTL has come
    with mock.patch.object(public.requests, "get", return_value=_Resp({"slots": {}})) as get:
        public.bundle()
        _wait_idle()
        assert get.call_count == 1, "the bundle was never asked for again after an unexpected error"
    assert public.bundle() == {"slots": {}}


def test_force_still_asks_and_waits():
    _reset()
    data = {"slots": {}}
    with mock.patch.object(public.requests, "get", return_value=_Resp(data)) as get:
        assert public.bundle(force=True) == data
        assert get.call_count == 1
    _reset()
    with mock.patch.object(public.requests, "get", side_effect=requests.Timeout("slow")):
        assert public.bundle(force=True) is None


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    print(f"{threading.active_count()} threads; {'FAILED' if failed else 'all passed'}")
    raise SystemExit(1 if failed else 0)
