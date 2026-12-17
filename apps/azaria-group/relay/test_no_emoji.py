"""No emoji in anything the group is sent (the owner, msg 3903) — the relay's own outage line opened with ⚠️ an hour
after it (msg 3974). Asked where each line leaves: say_group.no_emoji, commands.clean (every reply), tell_group (the
relay's own line) and the reports' poster.

    python3 test_no_emoji.py
"""
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import relay_group  # noqa: E402
import reports  # noqa: E402
import say_group  # noqa: E402


class NoEmoji(unittest.TestCase):
    def test_the_line_keeps_its_words_and_loses_its_emoji(self):
        self.assertEqual(say_group.no_emoji("⚠️ סוכן הקבוצה לא מצליח לקבל הודעות מאז 02:11."),
                         "סוכן הקבוצה לא מצליח לקבל הודעות מאז 02:11.")
        self.assertEqual(say_group.no_emoji("‏♻️ עבר לשיחה חדשה ✅ — 👨‍💻 עובד"), "‏עבר לשיחה חדשה — עובד")
        self.assertEqual(say_group.no_emoji("DGO-3151 · 12:05 ↔ «בדיקה»"), "DGO-3151 · 12:05 ↔ «בדיקה»")

    def test_a_line_without_an_emoji_keeps_its_spacing(self):
        table = "NAME  STATE\nmeet  up\n⚠️  פתוח"
        self.assertEqual(say_group.no_emoji(table), "NAME  STATE\nmeet  up\n פתוח")
        self.assertEqual(say_group.no_emoji("הדוח היומי ✅"), "הדוח היומי")

    def test_the_relays_own_line_goes_out_without_its_emoji(self):
        sent = []

        class R(io.BytesIO):
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def urlopen(req, timeout=0):
            sent.append(json.loads(req.data.decode("utf-8"))["text"])
            return R(b'{"ok": true, "result": {"message_id": 1}}')
        with mock.patch.object(relay_group.urllib.request, "urlopen", urlopen):
            relay_group.tell_group("t", "-1", relay_group.stuck_line(1796862000) if hasattr(relay_group, "stuck_line")
                                   else "⚠️ סוכן הקבוצה לא מצליח לקבל הודעות מאז 02:11. אנחנו מטפלים בזה.")
        self.assertTrue(sent and not say_group.EMOJI.search(sent[0]), sent)

    def test_the_relays_own_line_is_silent_inside_shabbat_and_rings_outside_it(self):
        # 2026-12-11 18:27, inside Shabbat: «DeepSeek has 0.8 days left» rang his phone (DGO-2981, DGO-3244)
        class R(io.BytesIO):
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        bodies = []

        def urlopen(req, timeout=0):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return R(b'{"ok": true, "result": {"message_id": 1}}')
        for quiet in (True, False):
            with mock.patch.object(relay_group.urllib.request, "urlopen", urlopen), \
                    mock.patch.object(relay_group, "_quiet_now", lambda q=quiet: q):
                relay_group.tell_group("t", "-1", "היתרה נגמרת בעוד יום")
        self.assertIs(bodies[0].get("disable_notification"), True)
        self.assertNotIn("disable_notification", bodies[1])

    def test_a_report_goes_out_without_emoji(self):
        bodies = []
        post = reports.telegram_post(lambda: "t", lambda: "-1", send=lambda url, body: bodies.append(body) or {})
        try:
            post("📊 הדוח היומי ✅")
        except Exception:                   # noqa: BLE001 — what the fake answers is not asked here
            pass
        self.assertTrue(bodies, "the poster sent")
        self.assertEqual(json.loads(bodies[0].decode("utf-8"))["text"], "הדוח היומי")


if __name__ == "__main__":
    unittest.main(verbosity=2)
