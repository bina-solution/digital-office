# «הנהלת חשבונות» (`accounting`) — the office's books

What it is FOR: one app owns accounting. It keeps the double-entry book of the business, writes the
Israeli reports (מע"מ תקופתי, מבנה אחיד 874/611/1214), and READS «מסמכים» so that a document that is an
accounting event lands in the books without a hand. It also serves the office's 12-chapter Israeli
accounting course. Words: an **entry** (פקודה) is a balanced journal line set; a **period** is a month;
a **rule** says which entry a document type makes; **derived VAT** means the document carried no VAT
and it was computed at the rate in force on its date.

## The door

```bash
GET  http://accounting:8982/healthz
GET  /api/state                 # entries, accounts, closed periods, «מסמכים» health, last sync
GET  /api/accounts              # the chart (Israel's base + this office's added ones)
POST /api/accounts              # {code,name,class} — a 4-digit code, unique
GET  /api/journal?from=&to=&account=&limit=
POST /api/journal               # {date,memo,lines:[{account,side,amount}],source?,source_ref?}
POST /api/journal/reverse       # {entry,memo} — a reversing entry; the original stays
GET  /api/trial-balance?from=&to=
GET  /api/profit-loss?from=&to= # also /api/balance-sheet?as_of=
GET  /api/vat?period=YYYY-MM
GET  /api/pcn874?period=YYYY-MM&business_id=…
GET  /api/forms/611?year=YYYY   # also /api/forms/1214
GET  /api/course                # the 12 chapters; /api/course/<NN> is one chapter's markdown
GET  /api/documents/classify    # what WOULD be posted, without posting
POST /api/documents/sync        # read «מסמכים» and post; ?dry=1 to only look
POST /api/periods/close         # {period} — after this, nothing lands in that month
```

Every answer is the office's envelope: `{"ok":true,"op":…,"data":…}`; a refusal is
`{"ok":false,"error":"…in Hebrew…"}` with 400/404/409/503.

## Rules the engine enforces (never work around them)

- **Balanced or nothing.** `sum(debit) != sum(credit)` is refused in agorot, not in floats.
- **Once per source.** `source`+`source_ref` is unique: a sync may run every 15 minutes and post
  nothing twice. Do not invent a source_ref — use the document's own id.
- **Immutable.** A posted entry is never edited or deleted. A correction is `reverse` (a real entry
  with the sides swapped), and the original keeps `reversed_by`.
- **Closed periods stay closed.** `POST /api/periods/close` is one-way; a late document goes into an
  open month with a note, never into the closed one.
- **Not every document is bookkeeping.** הצעת מחיר, הזמנה, NDA, דרישת תשלום, תעודת משלוח — kept by
  «מסמכים», NOT posted. A quote is not income; posting it would inflate the VAT return.
- **The rate follows the document's date**, never "today": `israel.vat_rate(date)`. Same for the
  allocation threshold (`israel.allocation_threshold(date)`): ₪25,000 → ₪20,000 → ₪10,000 → ₪5,000.
- **Amounts are agorot internally.** A shekel amount that arrives as a float is rounded once, at the door.

## Where the facts live

`server/israel.py` is the vocabulary: the chart, the VAT rate schedule, the allocation thresholds, the
osek-patur ceiling, the accountant's terms, the curriculum index, the document→entry rules. A fact that
changes with a date goes there as a row with `from`, never as a constant in a function.

## Traps

- `documents` is READ only. If it does not answer, `state.documents.ok` is false and the sync refuses
  with 503 — the book is left alone, it is never emptied.
- Classifying a document whose total is missing gives `skip: "אין סכום על המסמך"` — that means OCR has
  not filled it in yet, not that the document is harmless. Check «מסמכים» before saying a month is empty.
- The auto-sync (`ACCOUNTING_SYNC_SECONDS`, default 900) posts silently. After debugging a hand entry,
  read `/api/journal` before concluding an entry came from you.
- `balance-sheet.balanced` includes the period's result as equity. A `false` there is a real error in a
  hand-posted entry (most often a document posted with a wrong total), not a rounding gap.
