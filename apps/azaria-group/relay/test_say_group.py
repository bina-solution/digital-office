#!/usr/bin/env python3
"""What the group may never be told (say_group.INTERNAL), without Telegram:
    python3 apps/azaria-group/relay/test_say_group.py
The refused forms are the ones found in replies and in the dashboard's masking on 2026-11-05 (DGO-1352, DGO-1329);
the passed ones are what a reply to the owner says every day — numbers, versions, dates, the console he opens."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import say_group     # noqa: E402

#: a token's shape, assembled here so no token-shaped literal sits in the file
TOKEN = "1234567890:" + "A" * 20 + "b" * 15


class Internal(unittest.TestCase):

    def refused(self, text):
        self.assertTrue(say_group.internal(text), "should be refused: %r" % text)

    def passed(self, text):
        self.assertEqual(say_group.internal(text), "", "should pass: %r" % text)

    def test_private_addresses_also_at_the_end_of_a_sentence(self):
        for text in ("the door is 10.9.8.7.", "בכתובת 192.168.16.104.", "172.18.0.1, then", "100.64.0.1",
                     "the metadata 169.254.169.254", "10.79.3.1:9003"):
            self.refused(text)

    def test_the_loopback_in_every_spelling(self):
        for text in ("127.0.0.1", "127.0.1.1 answered", "0.0.0.0", "open localhost:3000", "LOCALHOST", "::1",
                     "ip ::1."):
            self.refused(text)

    def test_ipv6_unique_local_and_link_local(self):
        for text in ("fd12:3456:789a::1", "fe80::1c2b:3aff:fe4d", "FE80::1"):
            self.refused(text)

    def test_localhost_names_of_one_label_or_several(self):
        for text in ("console.localhost", "http://forge.console.localhost/x", "see console.localhost."):
            self.refused(text)

    def test_a_bare_service_and_an_office_host_with_a_port(self):
        self.refused("http://plane:9003/api")
        self.refused("git-accounts.macbook:9005")

    def test_a_bot_token_is_refused_and_never_echoed(self):
        why = say_group.internal("the token is " + TOKEN)
        self.assertTrue(why)
        self.assertNotIn(TOKEN, why)
        self.assertNotIn(TOKEN[:12], why)

    def test_what_a_reply_says_every_day_passes(self):
        for text in ("DGO-1352", "גרסה 1.2.3", "Microsoft Windows [Version 10.0.26200.9457]", "2026-11-05 17:47",
                     "0.45GB פנויים מתוך 16.8", "3 מתוך 3", "1.2.3.4.5 is not an address", "10.5%",
                     "https://console.staging.digital-office.co.il/#/m/plane.hp-laptop/bina/projects/p/issues/i",
                     "feedback: fine", "a::1", "msg 263", "מספר 0501234567"):
            self.passed(text)


class DeadLink(unittest.TestCase):
    """DGO-3068, his msg 3671: «לעולם אל תשלח לי קישור שלא עובד». Every link is asked before the group gets it."""

    def test_the_first_link_that_does_not_work_is_named(self):
        answers = {"https://ok.example/a": "", "https://ns.digital-office.co.il/x": "«ns.digital-office.co.il» does not resolve"}
        asked = []
        why = say_group.dead_link("see https://ok.example/a, then https://ns.digital-office.co.il/x.",
                                  ask=lambda u: asked.append(u) or answers[u])
        self.assertEqual(why, "«ns.digital-office.co.il» does not resolve")
        self.assertEqual(asked, ["https://ok.example/a", "https://ns.digital-office.co.il/x"])   # trailing «.» is not the link

    def test_a_message_whose_links_all_work_passes(self):
        self.assertEqual(say_group.dead_link("a https://ok.example/a and https://ok.example/a again", ask=lambda u: ""), "")
        self.assertEqual(say_group.dead_link("no link at all", ask=lambda u: "never asked"), "")

    def test_a_long_list_is_asked_only_to_its_limit(self):
        asked = []
        text = " ".join("https://s%d.example/" % i for i in range(20))
        say_group.dead_link(text, ask=lambda u: asked.append(u) or "")
        self.assertEqual(len(asked), say_group.LINK_MAX)

    def test_a_host_that_does_not_exist_is_said_in_words(self):
        self.assertIn("does not resolve", say_group.probe("https://no-such-host.invalid/x", timeout=3))


class ChatOfTitle(unittest.TestCase):
    """The watched list as the telegram app answered on 2026-11-20: the group was renamed after it became a
    supergroup, so its old title is carried by the dead id alone."""

    WATCHED = [{"id": -1234567892, "title": "Bina Solutions Main", "kind": "group", "migrated_to": -1001234567890},
               {"id": -1001234567890, "title": "בינה פתרונות ראשי", "kind": "group", "migrated_from": -1234567892}]

    def setUp(self):
        self.api = say_group.api
        say_group.api = lambda url: {"watched": self.WATCHED}

    def tearDown(self):
        say_group.api = self.api

    def test_the_old_title_follows_the_move(self):
        self.assertEqual(say_group.chat_id_of("Bina Solutions Main", ""), "-1001234567890")

    def test_the_new_title_is_the_supergroup(self):
        self.assertEqual(say_group.chat_id_of("בינה פתרונות ראשי", ""), "-1001234567890")

    def test_an_explicit_id_is_taken_as_given(self):
        self.assertEqual(say_group.chat_id_of("Bina Solutions Main", "-42"), "-42")


class NoGroupInTheCode(unittest.TestCase):
    """azg-203: no office's group is written in the sender — with no group given, it asks which, never guesses one."""

    def test_no_group_is_asked_for_never_guessed(self):
        saved = os.environ.pop("TELEGRAM_GROUP", None)
        try:
            with self.assertRaises(SystemExit) as caught:
                say_group.main(["say_group.py", "שלום"])
            self.assertIn("which group", str(caught.exception.code))
        finally:
            if saved is not None:
                os.environ["TELEGRAM_GROUP"] = saved


class PhoneText(unittest.TestCase):
    """The owner, msg 1943 («זה לא נראה טוב ולא ברור»): a Hebrew list whose lines started with «EXU-25» ran
    left-to-right on his phone. Every line of a Hebrew message starts right-to-left; `**…**` is a bold heading."""
    RLM = "‏"

    def test_every_line_of_a_hebrew_message_starts_right_to_left(self):
        text, entities = say_group.phone_text("עדכון ראשוני\nURB-25 בעלים ושלב לכל נכס — ברוך\n12 פתוחות\n\n🔄 בתהליך")
        lines = text.split("\n")
        self.assertEqual([ln[:1] == self.RLM for ln in lines], [True, True, True, False, True])
        self.assertEqual(lines[1], self.RLM + "EXU-25 בעלים ושלב לכל נכס — ברוך")
        self.assertEqual(lines[3], "", "an empty line stays empty")
        self.assertEqual(entities, [])

    def test_a_mark_already_there_is_not_doubled(self):
        text, _ = say_group.phone_text(self.RLM + "שלום")
        self.assertEqual(text, self.RLM + "שלום")

    def test_a_bold_title_behind_a_direction_mark_is_still_bold(self):
        # DGO-3544: route.post opens every message with a mark, so an answer that began «**הסיכום**» went out as
        # «‏**הסיכום**» — the stars shown, nothing bold
        text, entities = say_group.phone_text(self.RLM + "**הסיכום**\nהכל עובד.")
        self.assertEqual(text, self.RLM + "הסיכום\n" + self.RLM + "הכל עובד.")
        self.assertEqual(entities, [{"type": "bold", "offset": 1, "length": len("הסיכום")}])

    def test_an_english_dgos_marked_line_keeps_its_direction(self):
        # DGO-3486: an English DGO's own line opens with LRM; quoting more Hebrew letters than Latin ones never turns it
        # right-to-left, while the Hebrew line beside it still gets its RLM
        line = say_group.LRM + "Fix: run it now please, then ענית על השאלה הארוכה הזאת במלואה"
        text, _ = say_group.phone_text(line + "\nשורה בעברית")
        self.assertEqual(text, line + "\n" + self.RLM + "שורה בעברית")

    def test_a_message_that_is_not_hebrew_is_sent_as_written(self):
        msg = "Deploy done: v1.2 on vps1\nnext: DGO-12"
        self.assertEqual(say_group.phone_text(msg), (msg, []))

    def test_a_bold_line_becomes_a_bold_entity_counted_in_utf16(self):
        text, entities = say_group.phone_text("🏢 עדכון\n**נכסים**\nאחת — שתיים (EXU-2)")
        lines = text.split("\n")
        self.assertEqual(lines[1], self.RLM + "נכסים", "the asterisks are gone")
        # the offset counts the first line (RLM + 🏢 = 1 + 2 UTF-16 units, a space, «עדכון» 5, the newline) and the RLM
        first = say_group.utf16(lines[0]) + 1
        self.assertEqual(entities, [{"type": "bold", "offset": first + 1, "length": 5}])
        bolded = text.encode("utf-16-le")[entities[0]["offset"] * 2:(entities[0]["offset"] + entities[0]["length"]) * 2]
        self.assertEqual(bolded.decode("utf-16-le"), "נכסים")

    def test_asterisks_inside_a_line_are_left_alone(self):
        text, entities = say_group.phone_text("שלום **לך** וגם")
        self.assertEqual((text, entities), (self.RLM + "שלום **לך** וגם", []))

    def test_a_fenced_block_is_one_pre_entity_without_the_fences(self):
        # the owner, msg 3375: a calculation block arrived with its backticks and its numbers scrambled in the RTL line
        text, entities = say_group.phone_text("הטקסט:\n```\nסה״כ: 188.35 ₪\n- מדידה: 10133.1\n```\nוזהו")
        self.assertEqual(text, self.RLM + "הטקסט:\n" + "סה״כ: 188.35 ₪\n- מדידה: 10133.1" + "\n" + self.RLM + "וזהו")
        self.assertNotIn("```", text, "the fences themselves are not sent")
        self.assertEqual([e["type"] for e in entities], ["pre"])
        e = entities[0]
        cut = text.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2]
        self.assertEqual(cut.decode("utf-16-le"), "סה״כ: 188.35 ₪\n- מדידה: 10133.1")

    def cut(self, text, e):
        return text.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")

    def test_an_item_address_is_said_as_its_ref_with_the_address_inside(self):
        # the owner, msg 5535: «תפסיק לשלוח קישורים בצורה הזאת … שיראו רק DGO-3588 והקישור מוטמע בפנים» (DGO-3591)
        url = "https://console.bina-solutions.digital-office.co.il/#/m/project-pln/bina/browse/DGO-3588/"
        text, entities = say_group.phone_text(url + "\nלשכה של לקוח לדוגמה ליד הלשכה של דוגמה")
        self.assertEqual(text, self.RLM + "DGO-3588\n" + self.RLM + "לשכה של לקוח לדוגמה ליד הלשכה של דוגמה")
        self.assertNotIn("https://", text)
        (e,) = entities
        self.assertEqual((e["type"], self.cut(text, e), e["url"]), ("text_link", "DGO-3588", url))

    def test_the_messages_other_refs_link_to_the_same_console_and_a_block_is_left_alone(self):
        base = "https://console.bina-solutions.digital-office.co.il"
        text, entities = say_group.phone_text(
            base + "/go/DGO-3591 ראשון\nאחר כך DGO-3520 ו-DGO-2907, לא FOO-1x\n```\nDGO-1 בבלוק\n```\n**הכותרת DGO-461**")
        links = [(self.cut(text, e), e["url"]) for e in entities if e["type"] == "text_link"]
        self.assertEqual(links, [("DGO-3591", base + "/go/DGO-3591"), ("DGO-3520", base + "/go/DGO-3520"),
                                 ("DGO-2907", base + "/go/DGO-2907"), ("DGO-461", base + "/go/DGO-461")])
        self.assertIn("DGO-1 בבלוק", text, "a fenced block keeps its words, unlinked")
        bold = [self.cut(text, e) for e in entities if e["type"] == "bold"]
        self.assertEqual(bold, ["הכותרת DGO-461"], "a bold line keeps its bold around the link")

    def test_without_a_console_address_a_bare_ref_stays_as_written(self):
        self.assertEqual(say_group.phone_text("EXU-25 בעלים"), (self.RLM + "EXU-25 בעלים", []))

    def test_the_end_of_a_sentence_a_markdown_link_a_query_and_words_that_only_look_like_refs(self):
        # the second reader: a full stop after the address, «[DGO-7](…)», «?x=1», UTF-8 / SHA-256, an emoji before
        base = "https://console.bina-solutions.digital-office.co.il"
        text, entities = say_group.phone_text(
            "ראה %s/go/DGO-1. וגם [DGO-7](%s/go/DGO-7) ו-%s/go/DGO-3?x=1\n🔥 UTF-8, SHA-256 ו-DGO-9." % (base, base, base))
        links = [(self.cut(text, e), e["url"]) for e in entities if e["type"] == "text_link"]
        self.assertEqual(links, [("DGO-1", base + "/go/DGO-1"), ("DGO-7", base + "/go/DGO-7"),
                                 ("DGO-3", base + "/go/DGO-3?x=1"), ("DGO-9", base + "/go/DGO-9")])
        self.assertIn("DGO-1. וגם DGO-7 ו-DGO-3\n", text)
        self.assertIn("UTF-8, SHA-256", text)
        self.assertNotIn("https://", text)

    def test_a_block_gets_no_right_to_left_mark_and_an_empty_one_says_nothing(self):
        text, entities = say_group.phone_text("שלום\n```\n1 + 2\n```")
        self.assertEqual(text, self.RLM + "שלום\n1 + 2")
        self.assertEqual(entities, [{"type": "pre", "offset": say_group.utf16(self.RLM + "שלום\n"), "length": 5}])
        self.assertEqual(say_group.phone_text("שלום\n```\n\n```\nעוד"), (self.RLM + "שלום\n" + self.RLM + "עוד", []))


class OfficeFiles(unittest.TestCase):
    """The owner, msg 5821 (DGO-3660): «הקישור של follow.sh לא עובד זה צריך לקחת אותי לקובץ ביישום קבצים של הלשכה דרך
    הכונן של התקיית לשכה». The task updates of msg 5820 said «follow.sh» as plain words and Telegram linked them to the
    web site follow.sh (.sh is a country's domain). A file of the office is said with its address in «קבצים» inside it."""
    RLM = "‏"
    #: the address measured opening scripts/follow.sh on a phone, from vps1's console (ci-artifacts/dgo-3660/try3)
    FOLLOW = ("https://console.bina-solutions.digital-office.co.il/go/drive.hp-laptop/open/pc2NyaXB0cy9mb2xsb3cuc2g"
              "?drive=drive_host-dgo")
    TRACKED = ["scripts/follow.sh", "scripts/test_follow.sh", "AGENTS.md", "apps/a/app.py", "apps/b/app.py",
               "apps/azaria-group/hooks/say"]

    def setUp(self):
        saved = (say_group.FILES, say_group.DRIVE, os.environ.get("DGO_OFFICE_ID"))
        say_group.FILES, say_group.DRIVE = (lambda: self.TRACKED), (lambda: "drive_host-dgo")
        os.environ["DGO_OFFICE_ID"] = "hp-laptop"

        def back():
            say_group.FILES, say_group.DRIVE = saved[0], saved[1]
            if saved[2] is None:
                os.environ.pop("DGO_OFFICE_ID", None)
            else:
                os.environ["DGO_OFFICE_ID"] = saved[2]
        self.addCleanup(back)

    def cut(self, text, e):
        return text.encode("utf-16-le")[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")

    def said(self, text, entities, kind="text_link"):
        return [(self.cut(text, e), e.get("url")) for e in entities if e["type"] == kind]

    def test_a_bare_name_one_tracked_file_has_opens_that_file_in_the_files_app(self):
        text, entities = say_group.phone_text("ההחלטה איך follow.sh מחיל את הבחירה.")
        self.assertEqual(text, self.RLM + "ההחלטה איך follow.sh מחיל את הבחירה.", "the words are as written")
        self.assertEqual(self.said(text, entities), [("follow.sh", self.FOLLOW)])

    def test_its_path_opens_the_same_file(self):
        text, entities = say_group.phone_text("the script is scripts/follow.sh, and ./scripts/follow.sh too")
        self.assertEqual(self.said(text, entities), [("scripts/follow.sh", self.FOLLOW),
                                                     ("./scripts/follow.sh", self.FOLLOW)])

    def test_a_hebrew_prefix_a_line_number_and_a_full_stop_are_not_part_of_the_name(self):
        text, entities = say_group.phone_text("ב-follow.sh:12 ובקובץ AGENTS.md.")
        self.assertEqual([s for s, _ in self.said(text, entities)], ["follow.sh", "AGENTS.md"])

    def test_a_tracked_path_without_an_extension_links_too(self):
        text, entities = say_group.phone_text("the verb is apps/azaria-group/hooks/say")
        (shown, url), = self.said(text, entities)
        self.assertEqual(shown, "apps/azaria-group/hooks/say")
        self.assertIn("/go/drive.hp-laptop/open/p", url)

    def test_a_web_address_stays_a_web_address(self):
        msg = "see example.com and https://github.com/x/y/blob/main/scripts/follow.sh"
        self.assertEqual(say_group.phone_text(msg), (msg, []))

    def test_a_name_more_than_one_tracked_file_has_is_code_never_a_web_link(self):
        text, entities = say_group.phone_text("the fix is in app.py")
        self.assertEqual(self.said(text, entities), [])
        self.assertEqual(self.said(text, entities, "code"), [("app.py", None)])

    def test_without_the_drive_an_office_file_is_code_never_a_web_link(self):
        say_group.DRIVE = lambda: ""
        text, entities = say_group.phone_text("follow.sh")
        self.assertEqual([(e["type"], self.cut(text, e)) for e in entities], [("code", "follow.sh")])

    def test_a_bold_line_links_its_file_and_never_nests_code_in_the_bold(self):
        # the Bot API: bold may contain any entity but pre and code
        text, entities = say_group.phone_text("**follow.sh ו-app.py**")
        self.assertEqual(sorted(e["type"] for e in entities), ["bold", "text_link"])

    def test_a_block_and_an_items_address_are_left_alone(self):
        url = "https://console.bina-solutions.digital-office.co.il/go/DGO-3660"
        text, entities = say_group.phone_text(url + " follow.sh\n```\nbash scripts/follow.sh\n```")
        self.assertEqual(self.said(text, entities), [("DGO-3660", url), ("follow.sh", self.FOLLOW)])
        self.assertEqual([e["type"] for e in entities if e["type"] == "pre"], ["pre"])

    def test_no_index_reachable_says_the_words_as_before(self):
        say_group.FILES = lambda: []
        self.assertEqual(say_group.phone_text("follow.sh"), ("follow.sh", []))

    def test_an_e_mail_and_a_hashtag_are_not_files(self):
        for msg in ("write to person14.x@example.com", "the tag #follow.sh"):
            self.assertEqual(say_group.phone_text(msg), (msg, []), msg)

    def test_the_end_of_exactly_one_tracked_path_names_that_file(self):
        text, entities = say_group.phone_text("in hooks/say and in a/app.py, not in app.py")
        self.assertEqual([s for s, _ in self.said(text, entities)], ["hooks/say", "a/app.py"])
        self.assertIn("pYXBwcy9hL2FwcC5weQ", self.said(text, entities)[1][1], "apps/a/app.py, the one it ends")
        self.assertEqual(self.said(text, entities, "code"), [("app.py", None)])

    def test_a_files_own_path_names_it_though_a_deeper_copy_ends_the_same(self):
        # the second reader: .claude-plugin/marketplace.json went as code, apps/mcp/plugin/.claude-plugin/… ends the same
        self.TRACKED = self.TRACKED + ["deep/scripts/follow.sh", "apps/b/AGENTS.md"]
        text, entities = say_group.phone_text("scripts/follow.sh and AGENTS.md")
        self.assertEqual(self.said(text, entities), [("scripts/follow.sh", self.FOLLOW),
                                                     ("AGENTS.md", self.FOLLOW.replace("pc2NyaXB0cy9mb2xsb3cuc2g",
                                                                                       "pQUdFTlRTLm1k"))])

    def test_a_drive_that_answers_broken_never_stops_the_message(self):
        # the second reader: a reply http.client cannot read is no OSError — the send died with a traceback
        import http.client
        saved_api = say_group.api

        def broken(*a, **k):
            raise http.client.BadStatusLine("garbage")
        say_group.api, say_group.DRIVE = broken, None
        say_group._DRIVE.update(t=0.0, ttl=0, id="")
        self.addCleanup(lambda: (setattr(say_group, "api", saved_api), say_group._DRIVE.update(t=0.0, ttl=0, id="")))
        text, entities = say_group.phone_text("follow.sh")
        self.assertEqual([(e["type"], self.cut(text, e)) for e in entities], [("code", "follow.sh")])
        self.assertEqual(say_group._DRIVE["ttl"], say_group.DRIVE_MISS_S, "the miss is kept, not asked at every send")

    def test_a_slow_drive_after_a_known_id_keeps_the_link(self):
        # measured 18.12 14:2xZ in the live relay: one lookup in five took >3 s under memory pressure, and for the
        # next minute every file the bot named went as code instead of its link (msg 5821)
        saved_api = say_group.api

        def slow(*a, **k):
            raise TimeoutError("timed out")
        say_group.api, say_group.DRIVE = slow, None
        say_group._DRIVE.update(t=0.0, ttl=0, id="drive_host-dgo")
        self.addCleanup(lambda: (setattr(say_group, "api", saved_api), say_group._DRIVE.update(t=0.0, ttl=0, id="")))
        text, entities = say_group.phone_text("follow.sh")
        self.assertEqual(self.said(text, entities), [("follow.sh", self.FOLLOW)])
        self.assertEqual(say_group._DRIVE["ttl"], say_group.DRIVE_MISS_S, "asked again soon, the id kept meanwhile")

    def test_a_drive_list_without_the_folder_forgets_the_id(self):
        saved_api = say_group.api
        say_group.api, say_group.DRIVE = (lambda *a, **k: {"connections": []}), None
        say_group._DRIVE.update(t=0.0, ttl=0, id="drive_host-dgo")
        self.addCleanup(lambda: (setattr(say_group, "api", saved_api), say_group._DRIVE.update(t=0.0, ttl=0, id="")))
        text, entities = say_group.phone_text("follow.sh")
        self.assertEqual([(e["type"], self.cut(text, e)) for e in entities], [("code", "follow.sh")])
        self.assertEqual(say_group._DRIVE["id"], "", "a list that answers without the folder forgets it")

    def test_one_message_links_at_most_files_max_files(self):
        text, entities = say_group.phone_text("\n".join(["follow.sh"] * (say_group.FILES_MAX + 7)))
        self.assertEqual(len(entities), say_group.FILES_MAX)


class GitIndex(unittest.TestCase):
    """The relay's image has no git: the tracked files are read from the index itself — what `git ls-files` lists, in
    each of the index's versions."""

    def test_the_index_read_without_git_is_what_git_ls_files_lists(self):
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("git"):
            self.skipTest("no git here to compare with")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        names = ["scripts/follow.sh", "a/" + "deep-folder/" * 30 + "name.py", "שלום.md", "x", "apps/b/c/d.yaml"]
        for n in names:
            os.makedirs(os.path.join(d, os.path.dirname(n)), exist_ok=True)
            with open(os.path.join(d, n), "w") as f:
                f.write(n)

        def git(*a):
            return subprocess.run(["git", "-C", d, "-c", "core.quotepath=off", *a], check=True,
                                  capture_output=True, text=True).stdout
        git("init", "-q")
        git("add", *names[:-1])
        git("add", "-N", names[-1])               # intent-to-add: an extended entry, so the index is version 3
        for version in ("3", "4", "2"):
            if version == "2":
                git("rm", "-q", "--cached", names[-1])
            git("update-index", "--index-version", version)
            want = sorted(git("ls-files", "-z").split("\0")[:-1])
            self.assertEqual(sorted(say_group.tracked(os.path.join(d, ".git", "index"))), want, "version " + version)
        # a split index lists only what changed since its shared index: no list rather than a wrong one (second reader)
        git("update-index", "--split-index")
        self.assertEqual(say_group.tracked(os.path.join(d, ".git", "index")), [])


def png_head(w, h):
    """A PNG's first 24 bytes: the signature, IHDR's length and name, then width and height."""
    return b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big")


class UploadKind(unittest.TestCase):
    """The owner, msg 79: «תמונות כן תשלח פה רק מסמכים תשלח קישור» — an image is seen in place (a photo)."""

    def test_a_phone_screenshot_is_a_photo(self):
        self.assertEqual(say_group.upload_kind("shot.png", 200_000, png_head(780, 1688)), "photo")
        self.assertEqual(say_group.upload_kind("shot.PNG", 200_000, png_head(1080, 2400)), "photo")

    def test_an_image_whose_size_is_not_measured_goes_as_a_file(self):
        self.assertEqual(say_group.upload_kind("scroll.jpg", 900_000), "document")
        self.assertEqual(say_group.upload_kind("scroll.webp", 900_000), "document")

    def test_a_video_and_a_document_stay_as_they_were(self):
        self.assertEqual(say_group.upload_kind("tour.mp4", 5_000_000), "video")
        self.assertEqual(say_group.upload_kind("report.pdf", 300_000), "document")

    def test_an_image_outside_telegrams_photo_limits_goes_as_a_file(self):
        self.assertEqual(say_group.upload_kind("big.png", 11 * 1024 * 1024, png_head(780, 1688)), "document")
        self.assertEqual(say_group.upload_kind("long.png", 900_000, png_head(780, 16000)), "document")
        self.assertEqual(say_group.upload_kind("wide.png", 900_000, png_head(9000, 1200)), "document")

    def test_an_image_written_in_the_message_becomes_a_photo(self):
        """msg 3400 / DGO-2949: `![log4n4.png](/tmp//login4.png)` went out as literal text and his phone showed a path
        it cannot open. The path comes out of the words and the picture is posted; a path that is not a readable image
        stays in the text — never silently dropped."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            shot = os.path.join(d, "login4.png")
            with open(shot, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
            text, pics = say_group.take_images("הנה הצילום ![log4n4.png](%s) וזה הכל" % shot)
            self.assertEqual(pics, [(shot, "log4n4.png")])
            self.assertNotIn("![", text)
            self.assertIn("הנה הצילום", text)
            gone = os.path.join(d, "missing.png")
            text2, pics2 = say_group.take_images("![x](%s)" % gone)
            self.assertEqual(pics2, [])
            self.assertIn("![x]", text2)

    def test_a_png_whose_size_cannot_be_read_goes_as_a_file(self):
        self.assertEqual(say_group.upload_kind("odd.png", 1000, b"not a png at all, really!"), "document")
        self.assertEqual(say_group.upload_kind("short.png", 10, b"\x89PNG"), "document")


class CostUnderTheAnswer(unittest.TestCase):
    """DGO-3507 (msg 5002): an answer to his message says what that request has cost so far, from its record."""

    def setUp(self):
        import types
        self.recs = {("-100", "7"): {"cost": {"usd": 0.1416, "text": "$0.1416"}},
                     ("-100", "8"): {"cost": {"via": "claude", "text": "דרך Claude (מנוי)"}},
                     ("-100", "9"): {}}
        fake_desk = types.SimpleNamespace(_redis=lambda: None, load=lambda r, c, m: self.recs.get((str(c), str(m))),
                                          all_records=lambda r: list(self.recs.values()))
        fake_lang = types.SimpleNamespace(words=lambda table, code="": table[code or "he"], office=lambda: "he")
        self._saved = {k: sys.modules.get(k) for k in ("desk", "language")}
        sys.modules["desk"], sys.modules["language"] = fake_desk, fake_lang
        self.closed = []
        conn = types.SimpleNamespace(close=lambda: self.closed.append(1))
        self._say_redis, say_group.SAY_REDIS = say_group.SAY_REDIS, (lambda: conn)   # the guard's own way in

    def tearDown(self):
        say_group.SAY_REDIS = self._say_redis
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_no_redis_declared_no_line_and_no_dial(self):
        say_group.SAY_REDIS = None
        saved = {k: os.environ.pop(k, None) for k in ("REDIS_HOST", "REDIS_PASSWORD")}
        try:
            self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000), "תשובה")
        finally:
            os.environ.update({k: v for k, v in saved.items() if v is not None})

    def test_an_item_with_several_requests_says_their_total(self):
        self.recs[("-100", "7")]["holder"] = "DGO-1"
        self.recs[("-100", "10")] = {"holder": "DGO-1", "cost": {"usd": 0.3584, "text": "$0.3584"}}
        self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000),
                         "תשובה\n\nעלות עד כה: $0.1416 · בכל DGO-1: $0.5000")

    def test_one_request_on_its_item_says_no_total(self):
        self.recs[("-100", "7")]["holder"] = "DGO-2"
        self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000), "תשובה\n\nעלות עד כה: $0.1416")

    def test_item_total_mixes_dollars_and_claude(self):
        recs = [{"holder": "DGO-3", "cost": {"usd": 0.25}}, {"holder": "DGO-3", "cost": {"via": "claude"}},
                {"holder": "DGO-4", "cost": {"usd": 9}}]
        got = say_group.item_total(recs, "DGO-3")
        self.assertTrue(got.startswith("$0.2500 · "), got)
        self.assertEqual(say_group.item_total(recs, "DGO-4"), "")          # one request: the line already says it
        self.assertEqual(say_group.item_total(recs, ""), "")               # no item

    def test_requests_that_spent_nothing_do_not_make_a_total(self):
        # DGO-3515 on the live desk: 3 requests, one with a cost — the total would only repeat it
        recs = [{"holder": "DGO-5", "cost": {"usd": 0.0621, "text": "$0.0621"}}, {"holder": "DGO-5"},
                {"holder": "DGO-5", "cost": {}}]
        self.assertEqual(say_group.item_total(recs, "DGO-5"), "")

    def test_dollars_and_claude_in_one_request_count_as_claude(self):
        via = __import__("costs").via_words()["claude"]
        recs = [{"holder": "DGO-6", "cost": {"usd": 0.1, "text": "$0.1000 · " + via}},
                {"holder": "DGO-6", "cost": {"usd": 0.2, "text": "$0.2000"}}]
        self.assertEqual(say_group.item_total(recs, "DGO-6"), "$0.3000 · " + via)

    def test_a_total_that_fails_or_is_too_long_keeps_the_request_line(self):
        self.recs[("-100", "7")]["holder"] = "DGO-1"
        self.recs[("-100", "10")] = {"holder": "DGO-1", "cost": {"usd": 0.3584, "text": "$0.3584"}}
        line = "\n\nעלות עד כה: $0.1416"
        self.assertEqual(say_group.with_cost("x" * (1024 - len(line)), "-100", "7", 1024), "x" * (1024 - len(line)) + line)
        sys.modules["desk"].all_records = lambda r: 1 / 0
        self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000), "תשובה" + line)

    def test_the_connection_is_closed(self):
        say_group.with_cost("תשובה", "-100", "7", 4000)
        self.assertEqual(self.closed, [1])

    def test_a_cost_on_the_record_ends_the_answer(self):
        self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000), "תשובה\n\nעלות עד כה: $0.1416")
        self.assertTrue(say_group.with_cost("תשובה", "-100", "8", 4000).endswith("דרך Claude (מנוי)"))

    def test_no_cost_no_line_and_never_twice_or_past_the_limit(self):
        self.assertEqual(say_group.with_cost("תשובה", "-100", "9", 4000), "תשובה")        # nothing yet
        self.assertEqual(say_group.with_cost("תשובה", "-100", "", 4000), "תשובה")          # not an answer
        said = "תשובה\n\nעלות עד כה: $0.1416"
        self.assertEqual(say_group.with_cost(said, "-100", "7", 4000), said)                # already in it
        self.assertEqual(say_group.with_cost("x" * 1020, "-100", "7", 1024), "x" * 1020)    # a caption's limit

    def test_a_record_that_cannot_be_read_never_stops_the_answer(self):
        sys.modules["desk"].load = lambda r, c, m: (_ for _ in ()).throw(OSError("redis down"))
        self.assertEqual(say_group.with_cost("תשובה", "-100", "7", 4000), "תשובה")


class BoardLeftOff(unittest.TestCase):
    """DGO-3556: the pinned board, rewritten by hand, lost EXW's sign-in on 2026-12-17 while msg 4675 waited on it —
    an edit of the board now names each request that waits on him and has no point on it."""

    def blocked(self, n, needs, items, chat=-100):
        import desk
        rec = desk.new_record({"chat_id": chat, "message_id": n, "text": "בקשה"})
        desk.take(rec, items)
        return desk.block(rec, needs, "measured")

    def test_a_point_is_its_link_or_an_item_it_holds(self):
        exw = self.blocked(4675, "כניסה אחת עם החשבון של וילי — https://console.willi.example/#/m/bina-claude",
                           ["DGO-3321", "DGO-2868"])
        exu = self.blocked(5116, "להיכנס מחדש עם dev@exampleu באריח «קלוד דסקטופ»", ["DGO-3526"])
        board = "7. קלוד דסקטופ של דוגמה (DGO-3526)\nhttps://console.exampleu.example/#/m/bina-claude"
        self.assertEqual([r["message_id"] for r in say_group.left_off(board, [exw, exu], -100)], [4675])
        board += "\n8. קלוד דסקטופ של EXW\nhttps://console.willi.example/#/m/bina-claude"
        self.assertEqual(say_group.left_off(board, [exw, exu], -100), [], "its link is its point")
        self.assertEqual(say_group.left_off("8. EXW (DGO-2868)", [exw], "-100"), [], "…or an item it carries")
        for said in ("נכתב ב-DGO-2868", "ל־DGO-2868", "dgo-2868."):
            self.assertEqual(say_group.left_off(said, [exw], -100), [], said)

    def test_only_this_chats_requests_that_wait_on_him_and_whole_item_numbers(self):
        import desk
        other = self.blocked(1, "a step", ["DGO-1"], chat=-200)
        working = desk.new_record({"chat_id": -100, "message_id": 2, "text": "x"})
        desk.take(working, ["DGO-2"])
        near = self.blocked(3, "a step", ["DGO-286"])
        self.assertEqual(say_group.left_off("DGO-2868 · XDGO-286", [other, working], -100), [])
        self.assertEqual([r["message_id"] for r in say_group.left_off("DGO-2868 · XDGO-286", [near], -100)], [3],
                         "DGO-2868 and XDGO-286 are not DGO-286")

    def test_the_edit_names_what_is_left_off_and_a_desk_that_fails_never_fails_it(self):
        import contextlib
        import io
        import json
        import desk
        exw = self.blocked(4675, "כניסה אחת — https://console.willi.example/#/m/bina-claude", ["DGO-2868"])

        class Conn:
            def cmd(self, *a):
                if a[:2] == ("HGETALL", desk.REQUESTS):
                    return [desk.field(exw["chat_id"], exw["message_id"]), json.dumps(exw, ensure_ascii=False)]
                return []

            def close(self):
                pass

        calls = []
        saved = say_group.bot_call, say_group.SAY_REDIS
        say_group.bot_call = lambda tok, method, payload: calls.append(method) or (
            {"ok": True, "result": {"pinned_message": {"message_id": 5}}} if method == "getChat" else {"ok": True})
        try:
            for dial, named in ((Conn, True), (lambda: (_ for _ in ()).throw(OSError("no desk")), False)):
                say_group.SAY_REDIS = dial
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(say_group.edit("tok", "-100", "pinned", "1. דוגמה (DGO-3526)", False, True), 0)
                self.assertEqual("msg 4675" in err.getvalue(), named, err.getvalue())
        finally:
            say_group.bot_call, say_group.SAY_REDIS = saved
        self.assertEqual(calls, ["getChat", "editMessageText"] * 2)


class NamedBot(unittest.TestCase):
    """The office's one bot stands in for the default label only (msg 9342, DGO-4731)."""

    def token(self, label):
        def api(url, data=None, timeout=40):
            if url.endswith("/secret"):
                return {"secret": {"token": TOKEN}}
            return {"instances": [{"id": "i1", "protocol": "telegram_bot", "label": "Our bot"}]}
        was, say_group.api = say_group.api, api
        try:
            return say_group.bot_token(label)
        finally:
            say_group.api = was

    def test_the_default_label_and_its_own_name_find_the_one_bot(self):
        self.assertEqual(self.token(say_group.default_bot()), TOKEN)
        self.assertEqual(self.token("Our bot"), TOKEN)

    def test_a_named_bot_nobody_has_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.token("no-such-bot")
        self.assertIn("no-such-bot", str(e.exception))


if __name__ == "__main__":
    unittest.main(verbosity=1)
