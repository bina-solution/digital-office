---
title: API Tools
description: "apitools: reading documents (OCR) and the business documents ledger — and what is not legal by default yet."
---

## What it is

«API Tools» (`apitools`) gives the office two tools: reading documents (OCR) and a ledger of business documents. It is on in a new install. It has no tile: other apps use it, for example [INDOX](/en/apps/indox). Transcription was its third tool until December 2026; it is the app [Hear](/en/apps/hear) now.

## Reading documents (OCR)

By default, every document is read on the office's computer (`OCR_ENGINE=local`). A file can be up to 50 MB. Google Vision is used only if `OCR_ENGINE=google` is set, or if a single request asks for `?ocr_engine=google`.

## The documents ledger

Business, customers, items and documents, in the office's database. The screen on top of it is «My Docs» (`my-docs`), and it is off in a new install.

Three final actions, and there is no interface that undoes them. An office agent performs them only in the owner's own words:

- **Issuing a document** takes the next number, with no gaps, and freezes it.
- **Cancelling** issues a credit document.
- **Deleting** a customer or an item is a full deletion.

A first download of a document is a change too: the ledger records it as «original», and every download after it as «copy».

## From the command line

| Command | What it does |
|---|---|
| `./dgo apitools ocr-health` | Whether document reading answers |
| `./dgo apitools test` | The app's tests |

## What does not work yet today

- **A document the ledger issues is not legal by default yet.** The allocation number for Israeli invoices comes from a test implementation (`ALLOCATION_BACKEND=stub`), not from the Tax Authority. The digital signature is a development environment's self-signature, not an approved signature. For a document to be a legal original you need to connect the Tax Authority (`live`) and a signing certificate from an approved authority.

## Going further

- [INDOX](/en/apps/indox)
- [Hear](/en/apps/hear)
- [The apps](/en/apps)
