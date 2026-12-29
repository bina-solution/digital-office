"""dgo-cloud.member — a Bina Net account before it buys anything (DGO-4078).

The owner, 2026-12-23 (msg 7525): a person opens an account with Bina, gets a private area, «ברירת מחדל חשבון חדש
מאושר מקבל 10 זוז בשבוע», sets budgets for Azaria, and uses the models Bina provides from their own DGO.

  waiting    a sign-up is `mail` until its mailbox is proven, then `waiting` until an admin approves it
  the gift   10 Zooz a week from the approval on, in the wallet's `gift` bucket. One Zooz buys one shekel of service,
             so the wallet keeps it in agorot like the rest. It does not pile up: what is left of a week goes when the
             next one comes, so an account never holds more than one week of ours. It is this wallet's credit: the
             coin's own book (apps/zooz) does not know it yet
  keys       a router key the person makes for each DGO or tool, shown once, with a weekly budget of its own
  the models an account with no plan reaches only MEMBER_PROVIDERS: OpenAI, Anthropic and Google restrict selling raw
             access to their models (the research of DGO-1757, finding 4). A plan's own office reaches them all

Nothing here knows HTTP; server.py asks, this answers or raises Refused / NotFound.
"""
import secrets

from accounts import line, sha
from store import NotFound, Refused, dt, later, now, parse

GIFT = 1000                             # agorot: 10 Zooz
GIFT_DAYS = 7
MEMBER_PROVIDERS = ("deepseek",)
KEYS_MAX = 5
BUDGET_MAX = 100000                     # agorot a week


def budget_of(v):
    """A weekly budget in Zooz as a person writes it → agorot; empty → None, no limit but the wallet."""
    if v is None or str(v).strip() == "":
        return None
    try:
        a = int(round(float(v) * 100))
    except (TypeError, ValueError, OverflowError):
        raise Refused("תקציב הוא מספר, למשל 5.")
    if not 0 < a <= BUDGET_MAX:
        raise Refused("תקציב שבועי הוא בין 0.01 ל-1,000 זוזים. בלי תקציב? השאירו ריק.")
    return a


class Members:
    def __init__(self, store, log=print):
        self.s = store
        self.log = log

    # ── the account's standing ───────────────────────────────────────────────────────────────────────
    @staticmethod
    def state(a):
        return "approved" if a["approved_at"] else "waiting" if a["proven"] else "mail"

    def approved(self, aid):
        return bool(self.s.one("SELECT id FROM accounts WHERE id=? AND approved_at IS NOT NULL AND status='active'", aid))

    def ask(self, aid):
        """A proven mailbox asks to be approved → True the first time only (the admins are told once)."""
        with self.s.tx() as c:
            return c.execute("UPDATE accounts SET asked_at=? WHERE id=? AND asked_at IS NULL AND approved_at IS NULL "
                             "AND proven=1", (now(), aid)).rowcount == 1

    def approve(self, aid, actor):
        """→ True when this call approved it: a second click gives no second gift."""
        a = self.s.one("SELECT * FROM accounts WHERE id=?", aid)
        if not a:
            raise NotFound("אין חשבון כזה")
        if a["status"] != "active":
            raise Refused("החשבון מושבת. קודם מפעילים אותו.")
        if not a["proven"]:
            raise Refused("המייל של החשבון עוד לא אומת, ולכן אי אפשר לאשר אותו.")
        with self.s.tx() as c:
            took = c.execute("UPDATE accounts SET approved_at=?, approved_by=? WHERE id=? AND approved_at IS NULL "
                             "AND proven=1 AND status='active'", (now(), actor, aid)).rowcount
            if took:
                self._give(c, aid, now())
                self.s.audit(actor, "admin.account.approve", f"a:{aid}", {"gift": GIFT}, "", c)
        return bool(took)

    def cloud_wait(self, aid):
        """The person asks to hear when an office in the cloud opens for sale."""
        self.s.run("UPDATE accounts SET cloud_wait_at=? WHERE id=? AND cloud_wait_at IS NULL", now(), aid)
        self.s.audit(f"a:{aid}", "account.cloud_wait", f"a:{aid}")

    # ── the weekly gift ──────────────────────────────────────────────────────────────────────────────
    def _give(self, c, aid, at):
        ins = "INSERT INTO wallet(account_id,bucket,delta,kind,ref,note,created_at) VALUES (?,?,?,?,?,?,?)"
        b = self.s.balance(aid, c)
        left, owed = max(b["gift"], 0), max(-b["topup"], 0)
        c.execute(ins, (aid, "gift", GIFT, "credit", f"gift:{at}", "המתנה השבועית", now()))
        # a last call that cost more than was left stands as a debt in the top-up: paid here once, not every week again
        pay = min(owed, left + GIFT)
        if left > pay:
            c.execute(ins, (aid, "gift", pay - left, "expire", f"gift:{at}", "מה שנשאר מהשבוע שעבר", now()))
        if pay:
            c.execute(ins, (aid, "gift", -pay, "adjust", f"gift:{at}", "כיסוי חריגה", now()))
            c.execute(ins, (aid, "topup", pay, "adjust", f"gift:{at}", "כיסוי חריגה", now()))
        # the next one keeps the account's own weekday; weeks missed while the service was down are not made up
        nxt, today = parse(at), dt.datetime.now(dt.timezone.utc)
        while nxt <= today:
            nxt += dt.timedelta(days=GIFT_DAYS)
        c.execute("UPDATE accounts SET gift_next=? WHERE id=?", (nxt.isoformat(), aid))

    def give_due(self):
        """Every approved, active account whose week is over gets the next gift → how many did."""
        n = 0
        for a in self.s.all("SELECT id FROM accounts WHERE status='active' AND approved_at IS NOT NULL AND gift_next<=?",
                            now()):
            with self.s.tx() as c:          # read again inside: two sweeps never give twice
                r = c.execute("SELECT gift_next FROM accounts WHERE id=? AND status='active' AND gift_next<=?",
                              (a["id"], now())).fetchone()
                if r:
                    self._give(c, a["id"], r["gift_next"])
                    n += 1
        return n

    # ── keys and their budgets ───────────────────────────────────────────────────────────────────────
    def keys(self, aid):
        rows = self.s.all("SELECT id, prefix, name, budget, created_at, last_used FROM keys WHERE account_id=? AND "
                          "node_id IS NULL AND revoked_at IS NULL ORDER BY id", aid)
        return [dict(r, spent=self.spent(r["id"])) for r in rows]

    def spent(self, kid):
        """What a key cost in the last seven days — the window its budget is held against."""
        return int(self.s.one("SELECT COALESCE(SUM(cost),0) c FROM usage WHERE key_id=? AND created_at>=?", kid,
                              later(days=-7))["c"])

    def new_key(self, aid, name, budget):
        if not self.approved(aid):
            raise Refused("מפתח נפתח אחרי שהחשבון מאושר.")
        name, b = line(name, 60) or "הלשכה שלי", budget_of(budget)
        key = "dk_" + secrets.token_urlsafe(30)
        with self.s.tx() as c:
            n = c.execute("SELECT COUNT(*) n FROM keys WHERE account_id=? AND node_id IS NULL AND revoked_at IS NULL",
                          (aid,)).fetchone()["n"]
            if n >= KEYS_MAX:
                raise Refused(f"יש כבר {KEYS_MAX} מפתחות. מבטלים אחד כדי לפתוח חדש.")
            c.execute("INSERT INTO keys(prefix,hash,account_id,name,budget,created_at) VALUES (?,?,?,?,?,?)",
                      (key[:10], sha(key), aid, name, b, now()))
            self.s.audit(f"a:{aid}", "account.key.new", f"a:{aid}", {"prefix": key[:10], "budget": b}, "", c)
        return key

    def _mine(self, c, aid, kid):
        """Only a key the person made: a server's own key is the plan's, and lives and dies with it."""
        r = c.execute("SELECT * FROM keys WHERE id=? AND account_id=? AND node_id IS NULL AND revoked_at IS NULL",
                      (kid, aid)).fetchone()
        if not r:
            raise NotFound("אין מפתח כזה.")
        return r

    def set_budget(self, aid, kid, budget):
        b = budget_of(budget)
        with self.s.tx() as c:
            r = self._mine(c, aid, kid)
            c.execute("UPDATE keys SET budget=? WHERE id=?", (b, kid))
            self.s.audit(f"a:{aid}", "account.key.budget", f"a:{aid}", {"prefix": r["prefix"], "budget": b}, "", c)

    def revoke(self, aid, kid):
        with self.s.tx() as c:
            r = self._mine(c, aid, kid)
            c.execute("UPDATE keys SET revoked_at=? WHERE id=?", (now(), kid))
            self.s.audit(f"a:{aid}", "account.key.revoke", f"a:{aid}", {"prefix": r["prefix"]}, "", c)
