#!/usr/bin/env python3
"""test_bot_media — a file above the Bot API's 20 MB still comes, by the same bot (DGO-4486, msg 8801: 66.6 MB).
    python3 apps/telegram/tests/test_bot_media.py
"""
import asyncio
import io
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.modules.setdefault("requests", types.SimpleNamespace(get=None))   # the host has none; every call here is a fake
sys.path.insert(0, str(APP))
import bot_media  # noqa: E402


class Client:
    def __init__(self, *pieces):
        self.pieces = pieces

    async def iter_download(self, media, request_size, file_size):
        for p in self.pieces:
            yield p


class Bot(unittest.TestCase):
    def test_the_bot_is_the_labelled_one_or_the_only_one(self):
        a, b = {"id": "a", "protocol": "telegram_bot", "label": "x"}, {"id": "b", "protocol": "telegram_bot", "label": "y"}
        user = {"id": "u", "protocol": "telegram_user", "label": "y"}
        self.assertEqual(bot_media.pick_bot([user, a, b], "y"), b)
        self.assertEqual(bot_media.pick_bot([user, a], "y"), a)
        self.assertIsNone(bot_media.pick_bot([user, a, b], "z"), "two bots and no name: never a guess")

    def test_a_bot_that_is_only_in_the_env(self):
        def vault(rows):
            asked = []

            def get(url, timeout):
                asked.append(url)
                return types.SimpleNamespace(json=lambda: {"secret": {"token": "1:vault"}} if url.endswith("/secret")
                                             else {"instances": rows})
            return get, asked
        os.environ["AZARIA_GROUP_BOT_TOKEN"] = "2:env"
        try:
            get, asked = vault([])
            self.assertEqual((bot_media.bot_token(get), len(asked)), ("2:env", 1))
            get, _ = vault([{"id": "a", "protocol": "telegram_bot", "label": "x"}])
            self.assertEqual(bot_media.bot_token(get), "1:vault", "the vault's row wins when there is one")
        finally:
            del os.environ["AZARIA_GROUP_BOT_TOKEN"]

    def test_a_supergroups_number(self):
        self.assertEqual(bot_media.channel_id(-1001234567890), 1234567890)
        self.assertIsNone(bot_media.channel_id(-1234567892))

    def test_a_file_cut_short_is_a_failure(self):
        out = io.BytesIO()
        self.assertEqual(asyncio.run(bot_media.copy(Client(b"ab", b"c"), None, 3, out, print)), 3)
        self.assertEqual(out.getvalue(), b"abc")
        with self.assertRaises(bot_media.Refused):
            asyncio.run(bot_media.copy(Client(b"ab"), None, 3, io.BytesIO(), print))


class Main(unittest.TestCase):
    """main(): the token stays in memory, and a sign-out that failed does not lose a whole file."""

    def run_main(self, fetch):
        err, keep = io.StringIO(), (bot_media.bot_token, bot_media.fetch, bot_media.LOCK, sys.stderr, sys.stdout)
        with tempfile.TemporaryDirectory() as d:
            bot_media.bot_token, bot_media.fetch, bot_media.LOCK = lambda: "12:SECRET", fetch, d + "/lock"
            sys.stderr, sys.stdout = err, types.SimpleNamespace(buffer=io.BytesIO())
            try:
                return bot_media.main(["-1001", "7"]), err.getvalue()
            finally:
                bot_media.bot_token, bot_media.fetch, bot_media.LOCK, sys.stderr, sys.stdout = keep

    def test_a_refusal_never_carries_the_token(self):
        async def fetch(token, *_):
            raise RuntimeError("bad token " + token)
        rc, err = self.run_main(fetch)
        self.assertEqual(rc, 3)
        self.assertIn("***", err)
        self.assertNotIn("SECRET", err)

    def test_a_sign_out_that_failed_keeps_the_file(self):
        class Signed(Client):
            async def start(self, bot_token): ...
            async def get_entity(self, peer): ...
            async def get_messages(self, chat, ids):
                return types.SimpleNamespace(media=None, file=types.SimpleNamespace(size=3))
            async def log_out(self):
                raise ConnectionError("gone")
        tele = types.ModuleType("telethon")
        tele.TelegramClient = lambda *a, **k: Signed(b"abc")
        tele.types = types.SimpleNamespace(PeerChannel=int)
        sess = types.ModuleType("telethon.sessions")
        sess.StringSession = str
        kept = {k: sys.modules.get(k) for k in ("telethon", "telethon.sessions")}
        sys.modules.update({"telethon": tele, "telethon.sessions": sess})
        os.environ.update(TG_DEFAULT_API_ID="1", TG_DEFAULT_API_HASH="x")
        try:
            rc, err = self.run_main(bot_media.fetch)
        finally:
            for k, v in kept.items():
                sys.modules.pop(k) if v is None else sys.modules.update({k: v})
        self.assertEqual(rc, 0, err)
        self.assertIn("not signed out (ConnectionError)", err)


class Hook(unittest.TestCase):
    """hooks/media itself, in a checkout of stubs: which way it takes after the bot's answer."""

    def run_hook(self, bot_says: str, big: str, env_token: str = ""):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "scripts").mkdir()
            (root / "apps/telegram/hooks").mkdir(parents=True)
            (root / "scripts/lib.sh").write_text(f"read_env_value() {{ printf %s '{env_token}'; }}\n"
                                                 'dcx() { cat > "${REPO_ROOT}/program"; echo "$*" >> "${REPO_ROOT}/asked"; ' + big + '; }\n'
                                                 'npath() { printf %s "$1"; }\n')
            (root / "apps/telegram/bot_media.py").write_text("print('the program')\n")
            hook = root / "apps/telegram/hooks/media"
            hook.write_text((APP / "hooks/media").read_text(encoding="utf-8"), encoding="utf-8")
            dgo = root / "dgo"
            dgo.write_text(f'#!/usr/bin/env bash\necho "{bot_says}" >&2\nexit 3\n')
            dgo.chmod(dgo.stat().st_mode | stat.S_IXUSR)
            out = root / "file"
            r = subprocess.run(["bash", str(hook), "-1001", "7", str(out)], capture_output=True, text=True, timeout=60,
                               env={**os.environ, "TELEGRAM_URL": "http://127.0.0.1:9"})
            self.assertEqual(list(root.glob("file.*")), [], "the half file goes with the run")
            self.program = (root / "program").read_text() if (root / "program").exists() else ""
            asked = (root / "asked").read_text() if (root / "asked").exists() else ""
            return r, asked, out.read_text() if out.exists() else None, str(out)

    TOO_BIG = "media: Telegram refused getFile: Bad Request: file is too big"

    def test_too_big_for_the_bot_api_comes_over_mtproto(self):
        r, asked, got, path = self.run_hook(self.TOO_BIG, "printf whole")
        self.assertEqual((r.returncode, r.stdout.strip(), got), (0, path, "whole"), r.stderr)
        self.assertIn("exec -T telegram python - -1001 7", asked)

    def test_a_token_of_the_env_goes_in_on_stdin_alone(self):
        r, asked, got, _ = self.run_hook(self.TOO_BIG, "printf whole", env_token="12:ab_C-d")
        self.assertEqual((r.returncode, got), (0, "whole"), r.stderr)
        self.assertEqual(self.program, 'import os\nos.environ["AZARIA_GROUP_BOT_TOKEN"] = "12:ab_C-d"\nprint(\'the program\')\n')
        self.assertNotIn("12:ab_C-d", asked + r.stderr + r.stdout)
        for odd in ("", '1:a"; import os #'):
            self.run_hook(self.TOO_BIG, "printf whole", env_token=odd)
            self.assertEqual(self.program, "print('the program')\n", "what is not a token is never put in the program")

    def test_a_failed_big_read_leaves_no_half_file_and_says_why(self):
        r, _asked, got, _ = self.run_hook(self.TOO_BIG, "printf half; echo 'media: Telegram gave 4 of 9 bytes' >&2; return 3")
        self.assertEqual((r.returncode, got), (3, None))
        self.assertIn("4 of 9", r.stderr.splitlines()[-1], "the last line, which an agent quotes, says both refusals")

    def test_any_other_refusal_does_not_sign_the_bot_in(self):
        r, asked, _got, _ = self.run_hook("media: no file kept for message 7", "printf never")
        self.assertEqual((r.returncode, asked), (3, ""))


if __name__ == "__main__":
    unittest.main()
