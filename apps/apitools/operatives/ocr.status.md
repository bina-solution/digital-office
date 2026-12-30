---
id: ocr.status
title: The office's OCR — does apitools answer, and can it write what it reads
title_he: מצב ה־OCR של הלשכה
when:
  - מה מצב ה-OCR
  - ה-OCR עובד
  - זיהוי הטקסט במסמכים עובד
  - apitools עובד
  - ocr status
  - is ocr working
  - apitools health
inputs: {}
reaches_people: false
link: false
check: 'one line: OCR answers and its storage is writable or not, every worker busy (up, not down), or it did not answer — and that a health line does not prove a real read'
---
1. `./dgo apitools ocr-health` — apitools' own `/health` (apps/apitools/cli.py), read only.
2. `status: healthy` with `storage_accessible: true`: the container answers and can write what it reads. Say so, and
   that this proves neither the OCR provider's key nor a real read — a document through INDOX does.
3. `storage_accessible: false`: it answers but cannot write its storage, so documents will fail: say so.
4. A line starting `apitools: every worker is busy`: the pool is full and the container is up — busy, not down.
   Any other line starting `apitools:`, or a non-zero exit: say the check could not run (apitools did not answer),
   never "healthy".
5. Transcription is not here: it is «שמע»'s (`speech.status`, `./dgo hear health`, DGO-3808).
6. This only reads. Asked to run OCR, restart or change anything, say that this only read and nothing was done.
