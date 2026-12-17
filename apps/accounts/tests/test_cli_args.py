"""cli.py args: what an entity holds becomes `dgo forward-auth invite|telegram`'s arguments — one word each, never an
option (DGO-2632). An entity is written by more hands than the sign-in, so its mail «person7@example.com --admin» must not mint an
admin's invitation for a member's account.

    python3 apps/accounts/tests/test_cli_args.py      (plain python3: the API is a stand-in)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cli  # noqa: E402

FAIL: list = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def account(role="member", state="planned", email="examplen@example.org", name="דוגמה פרידברג", telegram=""):
    return {"name": "examplen", "role": role, "state": state,
            "entity": {"id": "ent_ad84a28d406a", "name": name, "email": email, "telegram": telegram}}


def args(acc, what, said=None):
    cli.call = lambda method, path, body=None: acc
    if said is None:
        said = acc["entity"]["email"] if what == "invite" else "249080408"
    try:
        return cli.args_for("examplen", what, said)
    except SystemExit as e:
        return f"refused: {e.code}"


check(args(account(role="admin"), "invite") == ["--admin", "examplen", "examplen@example.org", "דוגמה"], "an admin's invitation")
check(args(account(), "invite") == ["examplen", "examplen@example.org", "דוגמה"], "a member's invitation carries no --admin")
for bad in ["examplen@example.org --admin", "--person9@example.com", "-x@example.org", "a b@example.org", "examplen@example", "examplen"]:
    got = args(account(email=bad), "invite")
    check(isinstance(got, str) and got.startswith("refused"), f"mail {bad!r} → {got!r}")
check(args(account(name="--admin"), "invite") == ["examplen", "examplen@example.org", "examplen"],
      "a name that looks like an option is not the display: the user name is")
check(args(account(state="active"), "invite").startswith("refused"), "no invitation for an account already in")
# the recipient is named by whoever sends, and must be the entity's: a changed entity never redirects an invitation
check(args(account(role="admin"), "invite", said="other@example.org").startswith("refused"), "a mail that is not the entity's")
check(args(account(role="admin"), "invite", said="EXAMPLEN@example.org") == ["--admin", "examplen", "examplen@example.org", "דוגמה"],
      "the same mail in other capitals is the same recipient")
check(args(account(state="active", telegram="249080408"), "telegram", said="111111111").startswith("refused"),
      "an id that is not the entity's")
check(args(account(state="active", telegram="+972500000001, 249080408"), "telegram") == ["examplen", "249080408"],
      "the Telegram id, never the phone")
check(args(account(state="active", telegram="+972500000001"), "telegram").startswith("refused"), "a phone alone is no id")
cli.call = lambda method, path, body=None: account()
try:
    cli.args_for("--admin", "invite", "examplen@example.org")
    check(False, "a user name that is an option is refused")
except SystemExit:
    pass

if FAIL:
    print("FAIL\n  " + "\n  ".join(FAIL))
    sys.exit(1)
print("ok — test_cli_args")
