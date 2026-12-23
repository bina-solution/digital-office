# Operating `apitools` — כלי מסמכים (documents and OCR)

Two capabilities live here, both serving the document pipeline: `ocr` and `ledger`, on the web container
(`apitools:8080`). Speech-to-text is no longer here: it moved to the app «שמע» (`hear`, DGO-3808) — ask it.

## `ocr` — documents

`POST /documentOcr` (multipart `file`, at most 50 MB) returns a `file_hash` (md5 of the content)
plus the OCR JSON; `POST /documentJsonQuery` answers position-based questions over that result, and
takes that hash as its `file_id`. `?ocr_engine=local|google` picks the engine per request and skips
the cache. The engine is local unless `OCR_ENGINE=google` names Google Vision; the
`google-vision-key` connection probe is this app's `/health`. Depth: `apps/apitools/README.md`. Traps worth repeating: a query is bounded by
`APITOOLS_QUERY_SOFT_TIMEOUT` and a "find option" over a huge candidate list is what made that a
real limit; the bulkhead's slots are file locks, so two containers have two pools.

## `ledger` — מאגר המסמכים

`business`, `customers`, `items`, `documents` over the office's Postgres (`supabase-db`, tables
declared in `app.json` under `data.sql`); the screen in front of it is `my-docs`. The ledger is
mostly writes, and three are final: `issue` takes the next gapless number (and asks the tax
authority, with `ALLOCATION_BACKEND=live`) and freezes it, `cancel` issues a credit document, and `DELETE` on a customer or an item is a hard
delete — each only on the owner's words. `GET /documents/<id>/download` is a write too: the first
copy is marked «מקור». `send` only marks the document sent. No web screen, no `/manifest`. Verbs:
`./dgo apitools test [--no-up]`, and the read `ocr-health`.
