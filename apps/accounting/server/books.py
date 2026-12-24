"""books — the double-entry engine. One book per office, one journal, one truth.

The rules it enforces, because they are what makes a book a book:
  · every entry balances — sum(debit) == sum(credit), to the agora;
  · an entry lands in an open period, and a period that was closed is closed;
  · an entry is posted ONCE per source (`source` + `source_ref`), so a sync may run again and again;
  · a posted entry is immutable — a correction is a reversing entry, never an edit;
  · nothing is deleted. A cancelled entry carries `reversed_by`.

Amounts are integers in agorot. A float never touches the books.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import date

import israel

DATA = os.environ.get("ACCOUNTING_DATA", "/data")
BOOK = os.path.join(DATA, "book.json")


class Refused(Exception):
    def __init__(self, detail, code=400):
        super().__init__(detail)
        self.detail = detail
        self.code = code


def agora(v) -> int:
    """A money value to whole agorot. Strings, floats and ints all mean the same thing."""
    if v is None or v == "":
        return 0
    if isinstance(v, int):
        return v
    try:
        return int(round(float(str(v).replace(",", "").replace("₪", "").strip()) * 100))
    except (TypeError, ValueError):
        raise Refused("סכום שאינו מספר: %r" % (v,))


def shekels(v: int) -> float:
    return round(v / 100.0, 2)


def _today() -> str:
    return date.today().isoformat()


def _month(d: str) -> str:
    return str(d)[:7]


class Book:
    def __init__(self, path=BOOK):
        self.path = path
        self.lock = threading.RLock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.state = self._load()

    # ── state ─────────────────────────────────────────────────────────────────────────────────
    def _load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                st = json.load(f)
        else:
            st = {}
        st.setdefault("entries", [])
        st.setdefault("accounts", [])
        st.setdefault("closed", [])
        st.setdefault("sources", {})
        st.setdefault("seq", 0)
        st.setdefault("meta", {"created": _today(), "version": 1})
        return st

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    # ── the chart ─────────────────────────────────────────────────────────────────────────────
    def accounts(self):
        """Israel's chart as the base, plus every account this office added. A code is unique."""
        out = {a["code"]: a for a in israel.accounts()}
        for a in self.state["accounts"]:
            out[a["code"]] = a
        return [out[k] for k in sorted(out)]

    def account(self, code):
        for a in self.accounts():
            if a["code"] == str(code):
                return a
        return None

    def add_account(self, code, name, cls, nature=None, tag="custom"):
        code = str(code).strip()
        if not code.isdigit() or len(code) != 4:
            raise Refused("קוד חשבון הוא 4 ספרות (למשל 6095)")
        if self.account(code):
            raise Refused("חשבון %s כבר קיים" % code)
        if cls not in israel.CLASS_HE:
            raise Refused("סוג חשבון לא מוכר: %s" % cls)
        if nature not in ("debit", "credit"):
            nature = "debit" if cls in ("asset", "expense") else "credit"
        a = {"code": code, "name": name, "class": cls, "class_he": israel.CLASS_HE[cls],
             "nature": nature, "tag": tag,
             "statement": "balance" if cls in ("asset", "liability", "equity") else "pnl"}
        with self.lock:
            self.state["accounts"].append(a)
            self._save()
        return a

    # ── periods ──────────────────────────────────────────────────────────────────────────────
    def close_period(self, month):
        month = str(month)[:7]
        with self.lock:
            if month not in self.state["closed"]:
                self.state["closed"].append(month)
                self._save()
        return {"closed": sorted(self.state["closed"])}

    def is_closed(self, d):
        return _month(d) in self.state["closed"]

    # ── posting ──────────────────────────────────────────────────────────────────────────────
    def post(self, entry, actor="api"):
        """One journal entry. `lines` are {account, side, amount} in shekels or {amount_agorot}."""
        with self.lock:
            d = str(entry.get("date") or _today())[:10]
            try:
                date.fromisoformat(d)
            except ValueError:
                raise Refused("תאריך לא תקין: %s" % d)
            if self.is_closed(d):
                raise Refused("התקופה %s סגורה — פתחו אותה או רשמו בתקופה פתוחה" % _month(d), 409)

            lines = []
            for ln in entry.get("lines") or []:
                acct = self.account(ln.get("account"))
                if not acct:
                    raise Refused("חשבון לא קיים: %s" % ln.get("account"))
                amt = ln.get("amount_agorot")
                amt = int(amt) if amt is not None else agora(ln.get("amount"))
                if amt == 0:
                    raise Refused("שורה בסכום אפס — חשבון %s" % acct["code"])
                side = ln.get("side")
                if side not in ("debit", "credit"):
                    raise Refused("צד לא תקין: %r" % side)
                lines.append({"account": acct["code"], "name": acct["name"],
                              "side": side, "amount": abs(amt)})
            if len(lines) < 2:
                raise Refused("פקודה דו-צדדית דורשת לפחות שתי שורות")
            debit = sum(l["amount"] for l in lines if l["side"] == "debit")
            credit = sum(l["amount"] for l in lines if l["side"] == "credit")
            if debit != credit:
                raise Refused("הפקודה אינה מאוזנת: חובה %s, זכות %s"
                              % (shekels(debit), shekels(credit)))

            src = entry.get("source") or ""
            ref = str(entry.get("source_ref") or "")
            key = "%s|%s" % (src, ref) if src and ref else ""
            if key and key in self.state["sources"]:
                return {"posted": False, "already": self.state["sources"][key],
                        "reason": "already posted"}

            self.state["seq"] += 1
            rec = {
                "id": "je_%05d" % self.state["seq"],
                "seq": self.state["seq"],
                "date": d,
                "memo": (entry.get("memo") or "")[:400],
                "source": src,
                "source_ref": ref,
                "document": entry.get("document") or "",
                "lines": lines,
                "total": debit,
                "total_he": shekels(debit),
                "actor": actor,
                "posted_at": int(time.time()),
                "reversed_by": "",
            }
            self.state["entries"].append(rec)
            if key:
                self.state["sources"][key] = rec["id"]
            self._save()
            return {"posted": True, "entry": rec}

    def entry_of(self, source, ref):
        """The entry the books hold for this source document, or None."""
        with self.lock:
            eid = self.state["sources"].get("%s|%s" % (source, ref))
            return next((e for e in self.state["entries"] if e["id"] == eid), None) if eid else None

    def flag(self, entry_id, on):
        """Mark an entry as shown to a person for reversal, or clear the mark. Only a flagged entry is ever replaced: one
        a person reversed unasked was their own decision (and they may have posted the right one by hand)."""
        with self.lock:
            e = next((e for e in self.state["entries"] if e["id"] == entry_id), None)
            if e is not None and bool(e.get("flagged")) != bool(on):
                e["flagged"] = bool(on)
                self._save()

    def replace(self, entry, actor="api"):
        """Post a source again in the place of its entry, which was flagged and then reversed. A refusal leaves the source
        with the old entry, so the next pass tries again and nothing is lost on the way."""
        key = "%s|%s" % (entry["source"], entry["source_ref"])
        with self.lock:
            old = self.entry_of(entry["source"], entry["source_ref"])
            if not old or not (old.get("reversed_by") and old.get("flagged")):
                raise Refused("הפקודה הקיימת לא סומנה ובוטלה — לא נרשמת במקומה אחרת", 409)
            del self.state["sources"][key]
            try:
                return self.post(entry, actor=actor)
            except Refused:
                self.state["sources"][key] = old["id"]
                raise

    def reverse(self, entry_id, memo="", actor="api"):
        """A correction. The reversal is its own entry with the sides swapped; the original stays."""
        with self.lock:
            orig = next((e for e in self.state["entries"] if e["id"] == entry_id), None)
            if not orig:
                raise Refused("פקודה לא נמצאה: %s" % entry_id, 404)
            if orig.get("reversed_by"):
                raise Refused("הפקודה כבר בוטלה ב-%s" % orig["reversed_by"], 409)
            self.state["seq"] += 1
            rev = {
                "id": "je_%05d" % self.state["seq"],
                "seq": self.state["seq"],
                "date": _today(),
                "memo": ("ביטול %s: %s" % (entry_id, memo or orig.get("memo", "")))[:400],
                "source": "reversal",
                "source_ref": entry_id,
                "document": orig.get("document", ""),
                "lines": [{"account": l["account"], "name": l["name"],
                           "side": "credit" if l["side"] == "debit" else "debit",
                           "amount": l["amount"]} for l in orig["lines"]],
                "total": orig["total"], "total_he": orig["total_he"],
                "actor": actor, "posted_at": int(time.time()),
                "reverses": entry_id, "reversed_by": "",
            }
            self.state["entries"].append(rev)
            orig["reversed_by"] = rev["id"]
            self._save()
            return rev

    # ── reading the book ──────────────────────────────────────────────────────────────────────
    def entries(self, date_from=None, date_to=None, account=None, limit=500):
        out = []
        for e in self.state["entries"]:
            if date_from and e["date"] < date_from:
                continue
            if date_to and e["date"] > date_to:
                continue
            if account and not any(l["account"] == str(account) for l in e["lines"]):
                continue
            out.append(e)
        out.sort(key=lambda e: (e["date"], e["seq"]))
        return out[-limit:]

    def balances(self, date_from=None, date_to=None):
        """Every account that moved, with debit/credit totals and a signed balance in agorot.
        Sign: positive means the account's own nature side (asset/expense debit, others credit)."""
        moved = {}
        for e in self.entries(date_from=date_from, date_to=date_to, limit=10 ** 9):
            for l in e["lines"]:
                b = moved.setdefault(l["account"], {"debit": 0, "credit": 0})
                b[l["side"]] += l["amount"]
        out = []
        for code, b in moved.items():
            a = self.account(code) or {"code": code, "name": "(חשבון שנמחק)", "class": "asset",
                                       "class_he": "", "nature": "debit", "tag": ""}
            signed = b["debit"] - b["credit"]
            if a["nature"] == "credit":
                signed = -signed
            out.append({**a, "debit": b["debit"], "credit": b["credit"],
                        "debit_he": shekels(b["debit"]), "credit_he": shekels(b["credit"]),
                        "balance": signed, "balance_he": shekels(signed)})
        out.sort(key=lambda r: r["code"])
        return out

    def trial_balance(self, date_from=None, date_to=None):
        rows = self.balances(date_from, date_to)
        return {"rows": rows,
                "debit_total": sum(r["debit"] for r in rows),
                "credit_total": sum(r["credit"] for r in rows),
                "debit_total_he": shekels(sum(r["debit"] for r in rows)),
                "credit_total_he": shekels(sum(r["credit"] for r in rows)),
                "balanced": sum(r["debit"] for r in rows) == sum(r["credit"] for r in rows)}

    @staticmethod
    def _in_class(rows):
        """The balances as a statement adds them: on the side of the account's CLASS. An account that stands against its
        class (4090 «זיכויים» among the income, accumulated depreciation among the assets) is taken off, not added."""
        out = []
        for r in rows:
            side = "debit" if r["class"] in ("asset", "expense") else "credit"
            out.append(r if r["nature"] == side else {**r, "balance": -r["balance"], "balance_he": shekels(-r["balance"])})
        return out

    def pnl(self, date_from=None, date_to=None):
        rows = self._in_class(self.balances(date_from, date_to))
        income = [r for r in rows if r["class"] == "income"]
        expense = [r for r in rows if r["class"] == "expense"]
        inc = sum(r["balance"] for r in income)
        exp = sum(r["balance"] for r in expense)
        return {
            "from": date_from or "", "to": date_to or "",
            "income": [{k: r[k] for k in ("code", "name", "balance", "balance_he", "tag")} for r in income],
            "expense": [{k: r[k] for k in ("code", "name", "balance", "balance_he", "tag")} for r in expense],
            "income_total": shekels(inc), "expense_total": shekels(exp),
            "net": shekels(inc - exp),
            "gross": shekels(sum(r["balance"] for r in income if r["tag"] in ("sales",))),
            "cogs": shekels(sum(r["balance"] for r in expense if r["tag"] == "cogs")),
        }

    def balance_sheet(self, as_of=None):
        rows = self._in_class(self.balances(date_to=as_of))
        groups = {}
        for r in rows:
            if r["class"] not in ("asset", "liability", "equity"):
                continue
            groups.setdefault(r["class"], []).append(r)
        p = self.pnl(None, as_of)
        assets = sum(r["balance"] for r in groups.get("asset", []))
        liab = sum(r["balance"] for r in groups.get("liability", []))
        equity = sum(r["balance"] for r in groups.get("equity", []))
        # the period's result is equity that no entry has closed into 3040 yet
        result = int(round(p["net"] * 100))
        return {
            "as_of": as_of or _today(),
            "asset": [{k: r[k] for k in ("code", "name", "balance", "balance_he")} for r in groups.get("asset", [])],
            "liability": [{k: r[k] for k in ("code", "name", "balance", "balance_he")} for r in groups.get("liability", [])],
            "equity": [{k: r[k] for k in ("code", "name", "balance", "balance_he")} for r in groups.get("equity", [])],
            "assets_he": shekels(assets), "liabilities_he": shekels(liab),
            "equity_he": shekels(equity), "result_he": shekels(result),
            "equity_total_he": shekels(equity + result),
            "balanced": assets == liab + equity + result,
            "gap_he": shekels(assets - (liab + equity + result)),
        }

    # ── VAT ──────────────────────────────────────────────────────────────────────────────────
    def vat_return(self, period):
        """דו"ח מע"מ תקופתי: output from the income accounts' VAT, input from the input-VAT account."""
        period = str(period)[:7]
        rows = self.balances(period + "-01", period + "-31")
        out_vat = 0
        in_vat = 0
        taxable = 0
        exempt = 0
        zero = 0
        for r in rows:
            if r["tag"] == "vat_output":
                out_vat += r["credit"] - r["debit"]
            elif r["tag"] == "vat_input":
                in_vat += r["debit"] - r["credit"]
        # turnover, by the sales accounts' pre-VAT balance
        for e in self.entries(date_from=period + "-01", date_to=period + "-31", limit=10 ** 9):
            for l in e["lines"]:
                a = self.account(l["account"]) or {}
                if a.get("tag") != "sales":
                    continue
                # a credit note debits 4090 «הנחות מכר / זיכויים»: its side alone takes it off the turnover
                taxable += l["amount"] if l["side"] == "credit" else -l["amount"]
        due = out_vat - in_vat
        return {
            "period": period,
            "taxable_turnover_he": shekels(taxable),
            "zero_rated_he": shekels(zero),
            "exempt_he": shekels(exempt),
            "output_vat_he": shekels(out_vat),
            "input_vat_he": shekels(in_vat),
            "due_he": shekels(due),
            "due": due,
            "direction": "לתשלום" if due > 0 else ("להחזר" if due < 0 else "מאוזן"),
            "rate": israel.vat_rate(period + "-15"),
            "reporting": "חודשי" if abs(taxable) > israel.VAT_REPORTING["monthly_threshold"] * 100
                         else "דו-חודשי",
        }

    # ── PCN874 ──────────────────────────────────────────────────────────────────────────────
    def pcn874(self, period, business_id):
        """The ITA's périodic detailed report, as the fixed-width text the office files.
        One S1 record per sales transaction; a footer X with the count and the VAT control sum.
        Widths follow the published structure; amounts are whole shekels (agorot truncated)."""
        period = str(period)[:7]
        yyyymm = period.replace("-", "")

        def sh(v):
            return int(v // 100) if v >= 0 else -int((-v) // 100)

        def output_vat(e):                                 # a credit note's VAT is on the other side: it comes off
            return sum(l["amount"] if l["side"] == "credit" else -l["amount"]
                       for l in e["lines"] if l["account"] == "2100")

        recs = []
        for e in self.entries(date_from=period + "-01", date_to=period + "-31", limit=10 ** 9):
            vat = output_vat(e)
            if not vat:
                continue
            net = sum(l["amount"] for l in e["lines"]
                      if l["side"] == "credit" and (self.account(l["account"]) or {}).get("tag") == "sales")
            net -= sum(l["amount"] for l in e["lines"]
                       if l["side"] == "debit" and (self.account(l["account"]) or {}).get("tag") == "sales")
            ref = (e.get("document") or e.get("source_ref") or e["id"])[-9:].rjust(9, "0")
            cid = "000000000"
            recs.append("S1" + cid + ref.rjust(9, "0") + e["date"].replace("-", "")[:8]
                        + str(sh(net)).zfill(11) + str(sh(vat)).zfill(11))     # zfill keeps a minus in front
        head = "O" + str(business_id or "").rjust(9, "0") + yyyymm + time.strftime("%Y%m%d")
        total_vat = 0
        for e in self.entries(date_from=period + "-01", date_to=period + "-31", limit=10 ** 9):
            total_vat += output_vat(e)
        foot = "X" + str(len(recs)).rjust(9, "0") + str(sh(total_vat)).zfill(11)
        text = "\n".join([head] + recs + [foot])
        return {"period": period, "records": len(recs), "text": text,
                "vat_he": shekels(total_vat)}

    # ── uniform structure (מבנה אחיד) ────────────────────────────────────────────────────────
    def form_611(self, year):
        """דו"ח רווח והפסד במבנה האחיד: קוד חשבון, שם, סכום — לפי מחלקות 4/5/6/7/8."""
        p = self.pnl(str(year) + "-01-01", str(year) + "-12-31")
        rows = []
        for r in p["income"]:
            rows.append({"code": r["code"], "name": r["name"], "amount": r["balance_he"], "class": "הכנסות"})
        for r in p["expense"]:
            rows.append({"code": r["code"], "name": r["name"], "amount": r["balance_he"], "class": "הוצאות"})
        return {"year": year, "rows": rows, "net": p["net"], "form": "611"}

    def form_1214(self, year):
        """מאזן במבנה האחיד."""
        b = self.balance_sheet(str(year) + "-12-31")
        rows = []
        for r in b["asset"]:
            rows.append({"code": r["code"], "name": r["name"], "amount": r["balance_he"], "class": "רכוש"})
        for r in b["liability"]:
            rows.append({"code": r["code"], "name": r["name"], "amount": r["balance_he"], "class": "התחייבויות"})
        for r in b["equity"]:
            rows.append({"code": r["code"], "name": r["name"], "amount": r["balance_he"], "class": "הון"})
        return {"year": year, "rows": rows, "balanced": b["balanced"], "form": "1214"}


BOOK_SINGLETON = None


def book() -> Book:
    global BOOK_SINGLETON
    if BOOK_SINGLETON is None:
        BOOK_SINGLETON = Book()
    return BOOK_SINGLETON
