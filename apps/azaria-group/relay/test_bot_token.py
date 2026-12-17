"""The group's bot token: the vault's `telegram_bot` row, or — an office that declares its bot in .env, not in its vault
(Example shop, msg 2252) — AZARIA_GROUP_BOT_TOKEN, handed to the relay by compose. The vault's row wins.
Run: python3 -m unittest test_bot_token (from apps/azaria-group/relay)."""
import io
import json
import os
import unittest
from unittest import mock

import tests_offline  # noqa: F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import relay_group

ENV_TOKEN = "111111:" + "e" * 35
VAULT_TOKEN = "222222:" + "v" * 35


def vault(rows, secret=None):
    """A fake vault: its instance list, and one instance's secret."""
    def urlopen(url, timeout=None):
        if url.endswith("/api/instances"):
            return io.BytesIO(json.dumps({"instances": rows}).encode())
        return io.BytesIO(json.dumps({"secret": secret or {}}).encode())
    return urlopen


class BotToken(unittest.TestCase):
    def test_no_row_in_the_vault_takes_the_offices_declared_token(self):
        with mock.patch.dict(os.environ, {"AZARIA_GROUP_BOT_TOKEN": ENV_TOKEN}), \
                mock.patch.object(relay_group.urllib.request, "urlopen", vault([{"id": "x", "protocol": "telegram_user"}])):
            self.assertEqual(relay_group.bot_token("בוט טלגרם ראשי"), ENV_TOKEN)

    def test_the_vaults_row_wins_over_the_declared_token(self):
        rows = [{"id": "telegram_bot-1", "protocol": "telegram_bot", "label": "בוט טלגרם ראשי"}]
        with mock.patch.dict(os.environ, {"AZARIA_GROUP_BOT_TOKEN": ENV_TOKEN}), \
                mock.patch.object(relay_group.urllib.request, "urlopen", vault(rows, {"token": VAULT_TOKEN})):
            self.assertEqual(relay_group.bot_token("בוט טלגרם ראשי"), VAULT_TOKEN)

    def test_neither_is_no_token(self):
        env = {k: v for k, v in os.environ.items() if k != "AZARIA_GROUP_BOT_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(relay_group.urllib.request, "urlopen", vault([])):
            self.assertEqual(relay_group.bot_token("בוט טלגרם ראשי"), "")


if __name__ == "__main__":
    unittest.main()
