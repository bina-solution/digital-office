#!/usr/bin/env python3
"""media — a file the group was sent, read through the office's own bot (DGO-2626):
    python3 apps/azaria-group/relay/test_media.py
The case that made it: msg 1869's photo (2026-11-26) could never be opened once the owner's Telegram account sign-in was
revoked, although the office's bot is in the group."""
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("AZARIA_GROUP_DATA", tempfile.mkdtemp())
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import botsource  # noqa: E402
import media  # noqa: E402

GROUP = "-1003000000001"
TOKEN = "123456:" + "A" * 35


class Kv:
    def __init__(self):
        self.kv = {}

    def cmd(self, *a):
        if a[0] == "SET":
            self.kv[a[1]] = a[2]
            return "OK"
        if a[0] == "GET":
            return self.kv.get(a[1])
        raise AssertionError(a)


class FakeBot(media.Bot):
    """Telegram as the tests need it: a forwarded copy, deletes that fail a number of times, a file's bytes."""

    def __init__(self, token=TOKEN, forwarded=None, delete_fails=0, forward_error=None, data=b"JPEG", fetch_error=None):
        self.slept = []
        super().__init__(token, api="https://example.invalid/", sleep=self.slept.append)
        self.calls, self.forwarded, self.delete_fails = [], forwarded, delete_fails
        self.forward_error, self.data, self.fetch_error = forward_error, data, fetch_error

    def call(self, method, payload, timeout=30):
        self.calls.append((method, payload))
        if method == "forwardMessage":
            if self.forward_error:
                raise self.forward_error
            return self.forwarded
        if method == "deleteMessage":
            if self.delete_fails:
                self.delete_fails -= 1
                raise media.Refused("Telegram refused deleteMessage: Too Many Requests", retry_after=5)
            return True
        raise AssertionError(method)

    def fetch(self, file_id, out, timeout=120):
        if self.fetch_error:
            raise self.fetch_error
        out.write(self.data)
        return len(self.data)


def run_main(argv, r, bot):
    out, err, keep = io.BytesIO(), io.StringIO(), sys.stderr
    sys.stderr = err
    try:
        rc = media.main(argv, out=out, token_fn=lambda: bot.token, redis_fn=lambda: r, bot_fn=lambda tok: bot)
    finally:
        sys.stderr = keep
    return rc, out.getvalue(), err.getvalue()


class ForwardTests(unittest.TestCase):

    def test_a_file_kept_at_arrival_is_read_by_its_key(self):
        r = Kv()
        botsource.keep(r, GROUP, 2058, {"file_id": "big", "kind": "photo"})
        self.assertEqual(media.kept(r, GROUP, "2058"), {"file_id": "big", "kind": "photo"})
        self.assertIsNone(media.kept(r, GROUP, "2059"))

    def test_an_older_photo_is_read_through_a_silent_copy_that_is_deleted_and_kept(self):
        r = Kv()
        bot = FakeBot(forwarded={"message_id": 9001, "photo": [{"file_id": "s"}, {"file_id": "L", "file_size": 5}]})
        f, left = media.by_forward(bot, r, GROUP, "1869")
        self.assertEqual((f, left), ({"file_id": "L", "kind": "photo", "file_size": 5}, ""))
        fwd, dele = bot.calls
        self.assertEqual((fwd[0], fwd[1]["disable_notification"], fwd[1]["from_chat_id"]), ("forwardMessage", True, GROUP))
        self.assertEqual(dele, ("deleteMessage", {"chat_id": GROUP, "message_id": 9001}))
        self.assertEqual(media.kept(r, GROUP, "1869")["file_id"], "L", "found once, kept for next time")

    def test_the_copy_is_deleted_even_when_it_carries_no_file(self):
        r = Kv()
        bot = FakeBot(forwarded={"message_id": 9002, "text": "only words"})
        self.assertEqual(media.by_forward(bot, r, GROUP, "1870"), (None, ""))
        self.assertEqual(bot.calls[-1], ("deleteMessage", {"chat_id": GROUP, "message_id": 9002}))
        self.assertEqual(r.kv, {})

    def test_a_delete_telegram_asks_to_wait_for_is_tried_again_after_its_wait(self):
        bot = FakeBot(forwarded={"message_id": 9003, "photo": [{"file_id": "x"}]}, delete_fails=2)
        f, left = media.by_forward(bot, Kv(), GROUP, "1871")
        self.assertEqual((f["file_id"], left), ("x", ""))
        self.assertEqual(bot.slept, [5.0, 5.0], "the retry_after Telegram gave, twice")

    def test_a_copy_that_could_not_be_deleted_is_said_with_its_number_and_the_id_is_kept_first(self):
        r = Kv()
        bot = FakeBot(forwarded={"message_id": 9004, "photo": [{"file_id": "y"}]}, delete_fails=3)
        f, left = media.by_forward(bot, r, GROUP, "1872")
        self.assertIn("9004 is STILL in the group", left)
        self.assertEqual(media.kept(r, GROUP, "1872")["file_id"], "y", "the next run needs no copy")

    def test_a_delete_whose_answer_was_lost_and_then_is_not_found_was_done(self):
        bot = FakeBot(forwarded={"message_id": 9006, "photo": [{"file_id": "w"}]})
        answers = [media.Refused("Telegram did not answer deleteMessage (TimeoutError)", unknown=True),
                   media.Refused("Telegram refused deleteMessage: Bad Request: message to delete not found")]

        def call(method, payload, timeout=30):
            bot.calls.append((method, payload))
            if method == "forwardMessage":
                return bot.forwarded
            raise answers.pop(0)
        bot.call = call
        self.assertEqual(media.by_forward(bot, Kv(), GROUP, "1875")[1], "", "gone: nothing to tell anyone to delete")

    def test_a_plain_refusal_to_delete_is_not_tried_again(self):
        bot = FakeBot()
        tries = []

        def call(method, payload, timeout=30):
            tries.append(method)
            raise media.Refused("Telegram refused deleteMessage: Bad Request: message can't be deleted")
        bot.call = call
        self.assertIn("can't be deleted", bot.delete(GROUP, 9007))
        self.assertEqual(tries, ["deleteMessage"])

    def test_a_forward_whose_answer_was_lost_says_a_copy_may_be_in_the_group(self):
        bot = FakeBot(forward_error=media.Refused("Telegram did not answer forwardMessage (TimeoutError)", unknown=True))
        with self.assertRaises(media.Refused) as e:
            media.by_forward(bot, Kv(), GROUP, "1873")
        self.assertIn("a copy may be in the group", str(e.exception))


class MainTests(unittest.TestCase):

    def test_a_kept_file_is_written_and_said(self):
        r = Kv()
        botsource.keep(r, GROUP, 2058, {"file_id": "big", "kind": "photo"})
        rc, data, err = run_main([GROUP, "02058"], r, FakeBot())
        self.assertEqual((rc, data), (0, b"JPEG"), "an id written 02058 is message 2058")
        self.assertIn("kept at arrival", err)

    def test_no_kept_file_without_forward_is_said_and_nothing_is_forwarded(self):
        bot = FakeBot()
        rc, data, err = run_main([GROUP, "2062"], Kv(), bot)
        self.assertEqual((rc, data, bot.calls), (3, b"", []))
        self.assertIn("--forward", err)

    def test_a_copy_left_in_the_group_still_gives_the_file_and_fails_the_run(self):
        bot = FakeBot(forwarded={"message_id": 9005, "photo": [{"file_id": "z"}]}, delete_fails=3)
        rc, data, err = run_main([GROUP, "1874", "--forward"], Kv(), bot)
        self.assertEqual((rc, data), (4, b"JPEG"))
        self.assertIn("9005 is STILL in the group", err)

    def test_a_copy_left_in_the_group_is_said_even_when_the_read_then_fails(self):
        bot = FakeBot(forwarded={"message_id": 9008, "video": {"file_id": "v"}}, delete_fails=3,
                      fetch_error=media.Refused("Telegram refused getFile: Bad Request: file is too big"))
        rc, data, err = run_main([GROUP, "1876", "--forward"], Kv(), bot)
        self.assertEqual((rc, data), (3, b""))
        self.assertIn("forwarded copy 9008 made", err)
        self.assertIn("9008 is STILL in the group", err)
        self.assertIn("file is too big", err)

    def test_a_forwarded_message_without_a_file_does_not_advise_forward_again(self):
        bot = FakeBot(forwarded={"message_id": 9009, "text": "words"})
        rc, _, err = run_main([GROUP, "1877", "--forward"], Kv(), bot)
        self.assertEqual(rc, 3)
        self.assertIn("carries no file", err)
        self.assertNotIn("`--forward` reads", err)

    def test_an_error_never_carries_the_token(self):
        r = Kv()
        botsource.keep(r, GROUP, 2063, {"file_id": "f", "kind": "photo"})
        leak = ValueError("URL can't contain control characters. '/file/bot%s/photos/a b.jpg'" % TOKEN)
        rc, _, err = run_main([GROUP, "2063"], r, FakeBot(fetch_error=leak))
        self.assertEqual(rc, 3)
        self.assertNotIn(TOKEN, err)
        self.assertIn("***", err)

    def test_usage_is_refused_before_anything_is_asked(self):
        bot = FakeBot()
        self.assertEqual(run_main(["abc", "1"], Kv(), bot)[0], 2)
        self.assertEqual(run_main([GROUP], Kv(), bot)[0], 2)
        self.assertEqual(run_main([GROUP, "0"], Kv(), bot)[0], 2)
        self.assertEqual(bot.calls, [])


class Resp(io.BytesIO):
    """A download: its bytes, and what the server declared (a piece-wise read of a cut one returns b"", never raises)."""

    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(length)} if length is not None else {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FetchTests(unittest.TestCase):

    def fetch(self, resp, info):
        seen = {}

        def fake_urlopen(url, timeout=0):
            seen["url"] = url
            return resp
        bot = media.Bot(TOKEN, api="https://example.invalid/")
        bot.call = lambda method, payload, timeout=30: info
        keep = media.urllib.request.urlopen
        media.urllib.request.urlopen = fake_urlopen
        try:
            out = io.BytesIO()
            return bot.fetch("id", out), out.getvalue(), seen
        finally:
            media.urllib.request.urlopen = keep

    def test_the_file_path_is_quoted_and_the_bytes_are_streamed(self):
        size = media.CHUNK + 10
        n, data, seen = self.fetch(Resp(b"x" * size, size), {"file_path": "photos/a b.jpg", "file_size": size})
        self.assertEqual((n, len(data)), (size, size))
        self.assertTrue(seen["url"].endswith("/photos/a%20b.jpg"))

    def test_a_download_cut_short_of_what_the_server_declared_is_refused(self):
        with self.assertRaises(media.Refused) as e:
            self.fetch(Resp(b"x" * 300, 1000), {"file_path": "photos/p.jpg"})
        self.assertIn("300 bytes, the server declared 1000", str(e.exception))

    def test_a_download_short_of_the_size_telegram_gave_is_refused(self):
        with self.assertRaises(media.Refused) as e:
            self.fetch(Resp(b"x" * 300), {"file_path": "photos/p.jpg", "file_size": 999})
        self.assertIn("Telegram said 999", str(e.exception))


if __name__ == "__main__":
    unittest.main()
