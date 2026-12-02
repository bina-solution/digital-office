#!/usr/bin/env python3
"""test_speech_tab — «דיבור וקול» is its sources AND every speech headline from any source (msg 1986).

    python3 apps/newsflow/test_speech_tab.py

The owner saw an Israeli speech-to-text model top Hugging Face's Open ASR leaderboard in a photo, not in this app,
and asked «לקבל חדשות כאלה ביישום חדשות». Such a story arrives filed under its source's category (geektime is
«startups»), so the tab is computed like «הזדמנויות»: the speech sources, plus a headline that names the craft.
The tab's count on the screen is the same set. A headline that only CONTAINS the letters "asr" is not speech.
"""
import importlib.util
import os
import sqlite3
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="newsflow-speech-")
os.environ["NEWSFLOW_DB"] = os.path.join(TMP, "newsflow.db")
os.environ["NEWSFLOW_TASKS"] = os.path.join(TMP, "tasks.json")
os.environ["NEWSFLOW_SEEN"] = os.path.join(TMP, "source-seen.json")
spec = importlib.util.spec_from_file_location("newsflow_main_speech", os.path.join(HERE, "main.py"))
nf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nf)
nf.init()

ROWS = [
    ("https://www.geektime.co.il/yoob-asr", "הסטארטאפ מבאר שבע שמוביל את דירוג זיהוי הדיבור של Hugging Face", "geektime", "startups"),
    ("https://the-decoder.com/x", "A new speech-to-text model beats Whisper on nine English test sets", "the-decoder", "ai-economy"),
    ("https://huggingface.co/ivrit-ai/whisper-large-v3-turbo", "ivrit-ai/whisper-large-v3-turbo Automatic Speech Recognition", "ivrit-ai-hf", "speech"),
    ("https://www.calcalist.co.il/x", "מערכת תמלול חדשה לבתי המשפט נכנסת לשימוש", "calcalist", "israel"),
    ("https://www.timesofisrael.com/nasrallah", "Hezbollah marks a year since Nasrallah's killing with a rally in Beirut", "timesofisrael", "israel"),
    ("https://techcrunch.com/x", "A cloud provider cuts the price of its GPU instances by a third", "techcrunch", "tech"),
]


def add(url, title, source, category, at):
    c = sqlite3.connect(nf.DB)
    c.execute("insert or ignore into articles(url_key,url,title,source,category,found_at,first_seen_at) values (?,?,?,?,?,?,?)",
              (nf.url_key(url), url, title, source, category, at, at))
    c.commit()
    c.close()


class SpeechTab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for i, row in enumerate(ROWS):
            add(*row, at="2026-11-27T10:%02d:00Z" % i)

    def test_the_tab_is_its_sources_and_every_speech_headline(self):
        got = {r["source"] for r in nf.news("speech", 60)["items"]}
        self.assertEqual(got, {"geektime", "the-decoder", "ivrit-ai-hf", "calcalist"})

    def test_letters_inside_a_word_are_not_speech(self):
        self.assertNotIn("timesofisrael", {r["source"] for r in nf.news("speech", 60)["items"]})

    def test_the_count_is_the_same_set(self):
        speech = next(c for c in nf.categories()["categories"] if c["id"] == "speech")
        self.assertEqual(speech["articles"], 4)

    def test_a_story_keeps_its_own_category(self):
        geek = next(r for r in nf.news("speech", 60)["items"] if r["source"] == "geektime")
        self.assertEqual(geek["category"], "startups")
        self.assertIn("geektime", {r["source"] for r in nf.news("startups", 60)["items"]})

    def test_the_speech_sources_are_declared_once(self):
        slugs = [s for s, _, _ in nf.SOURCES]
        for slug in ("hf-asr-trending", "ivrit-ai-hf", "aa-speech-to-text", "open-asr-leaderboard-prs"):
            self.assertEqual(slugs.count(slug), 1, slug)
        self.assertEqual(len(slugs), len(set(slugs)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
