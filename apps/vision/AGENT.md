# Operating `vision` — «ראייה», the DGO's eyes (DGO-3810)

Everything in the DGO that has to SEE a document or a picture goes through here, as everything that hears goes through
`hear` and everything that speaks through `voice` (the owner, msg 6179, DGO-3807). Today it reads text (Hebrew and
English) out of PDFs, photographs and scans, and answers questions about what it read. Never start an OCR engine of your
own, and never call an outside one directly.

```bash
./dgo vision read invoice.pdf              # the text; [--json] [--engine google] [--again]
./dgo vision find <file_id> 'סה"כ'          # what is written after a label; exit 1 when nothing is
./dgo vision jobs|health|cancel <id>|flow
```

From a program on the network, `http://vision:8080`:
- `POST /read` — the file as the body (`?name=`) or as the form field `file`. Answers `202 {id}`; then `GET /job?id=`
  until `status` is `done` (`text`, `words`, `engine`, `file_id`) or `failed` (`error`). `?wait=1` holds the line instead.
  `?engine=local|google`, `?again=1` reads anew what the engine remembers.
- `POST /find` `{"file_id": …, "after": "a label" | [labels]}` → `{"value": "…" | null}`. `null` is an answer, not a fault.
- The engine's own routes pass through unchanged: `/documentOcr`, `/documentJsonQuery` (the rich questions: tables, areas,
  validations), `/documentDraw`, `/pdfToJpeg`, `/documentImage`, `/documentOcrDraw`, `/docExists`. A caller of `apitools`
  moves here by changing its address alone. No other route of `apitools` is reachable.
- PDF, PNG and JPEG (the screen turns another picture into a JPEG itself), at most 50 MB, three readings at once; `429` means ask again in a moment.

**The engine is `apitools`** (the capability `ocr`), and that is a stage, not the end. This app is the door; the engine's
code moves in after its callers do (DGO-3810). INDOX, my-docs, accounting, bs-group, chat and n8n workflows still call
`apitools` by name: do not move INDOX's before the others were seen working.

**What it costs** (the HP, 2026-12-29, load about 95): a PDF with a text layer, 378 words, 5.5 s; a scanned invoice, 530
words, 38 s. A second reading of the same file comes from the engine's memory.

**What it keeps:** nothing on disk. A text is in memory for an hour (the last twenty), the list has kinds, sizes and
times and never a name or a word, and neither has the log. A restart forgets it: read again. `apitools` keeps its own cache.

**A problem:**
- `health` says the engine is down → `./dgo status apitools`; this app does not start it.
- The text is poor → open the page with «סימון המילים שזוהו» on the screen: a box that is missing is the picture's fault
  (dark, crooked, small), a box with a wrong word is the engine's. `--engine google` needs that connection in the vault.
- `find` gives the wrong word → it takes the nearest word after the label in reading order; ask `/documentJsonQuery` with
  validations.

Tests: `python3 apps/vision/tests/test_app.py` (a fake engine, no network).
