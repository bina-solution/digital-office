# The owner's requests, 2026-11-13 → 2026-12-13 — v1 analysis (DGO-3282)

781 requests he wrote in the group (the rows: the office's drive, README.md), built 2026-12-13 from the desk, the group's store and 837
session logs. **Measured** below means read from the office's records by `build.py`; **judged** means one reader per
row by `RUBRIC.md`, from that row's facts (nine readers, 781 of 781 rows; 42 rows judged again after the facts were
corrected, and 4614 by hand as the example).

## Time to the first reply he saw (measured)

His three buckets — from the relay's receipt of his message to the first bot message he could read under it:

| < 0.3 s | < 1 s | ≥ 1 s | no reply linked | unknown |
|---|---|---|---|---|
| **0** | **36** | **672** | 69 | 4 |

The 36 under a second are mostly not answers: **22 are the relay's own lines** («⏳ @deepseek — קיבלתי, התשובה תיכתב
כאן», «@dsp → … מחובר»), **12 are a model's opening** (quick.py's first words on a «/ds» route), 2 a session's reply.

| < 1 s | < 5 s | < 30 s | < 2 min | < 10 min | < 1 h | ≥ 1 h | none | unknown |
|---|---|---|---|---|---|---|---|---|
| 36 | 82 | 44 | 82 | 138 | 188 | 137 | 69 | 5 |

Median **7 min** (419 s; a quarter under 36 s, a quarter over 39 min). By what that first message was: a route's
opening, median **2.5 s** (95 requests); the session's own answer, median **5.7 min** (225); anything else — a relay
line, another session's reply under his — median **17 min** (388).

## By door (measured; verdicts judged)

| door | requests | < 1 s | median to first reply | median commands | ≥ 30 commands | no reply linked | good | partial | bad | no answer |
|---|---|---|---|---|---|---|---|---|---|---|
| the answerer on Claude (Opus) | 396 | 1 | 24 min | 12 | 74 | 48 | 90 | 297 | 7 | 2 |
| «/ds» route (DeepSeek) | 168 | 21 | 2 s | 21 | 62 | 0 | 51 | 95 | 22 | 0 |
| the answerer on DeepSeek | 114 | 3 | 8 min | 15 | 20 | 1 | 16 | 91 | 7 | 0 |
| no session found | 43 | 11 | 2 s | — | — | 20 | 15 | 10 | 1 | 17 |
| «@opus/@sonnet» route (Claude) | 27 | 0 | 3 min | 4 | 7 | 0 | 2 | 18 | 7 | 0 |
| «@gemini» route | 23 | 0 | 26 s | 1 | 1 | 0 | 8 | 8 | 7 | 0 |
| other (empty model, local qwen) | 10 | 0 | — | 0 | 0 | 0 | 0 | 7 | 3 | 0 |

The Claude answerer had its own first words after a median **12 s** inside its session; the group saw its first reply
after a median **24 min** — it posts only with `say-group`, and every message waits for the one session's turn (123
requests were handed over in a backlog of 2–5 at once).

## Commands (measured)

Per request, in the session that took it: median **13**, mean 20.8, 90th percentile 48, max 181; 57 with none, **164
with 30 or more**. Counting every session that touched it (desk lanes on 443 requests): **38,823 commands** in the
month.

## Context (judged, and measured for files)

- **Given** — what reached the agent held what the request needs: yes 603 · partial 172 · no 6.
- **Found** — the agent reached the right context before acting: yes 559 · partial 96 · **no 48** · not needed 78.
- **Files**: 237 requests came with a photo, voice or file; the session that took it opened it in **125**; any
  session did in 171 — **66 were never opened**.

## Outcome (judged)

good **182** (23%) · partial **526** (67%) · bad **54** (7%) · no answer 19.

The one failure that cost him most, per request: `slow_first_answer` **331** · `provider_failure` **78** ·
`promise_no_delivery` 31 · `other` 31 · `claimed_unverified` 25 · `over_explored` 24 · `misread_request` 20 ·
`asked_instead_of_doing` 18 · `no_answer` 17 · `wrong_context` 14 · `ignored_media` 10 · none 182.

## The three worst patterns

### 1. He waits minutes to hours for a first word — 331 requests (42%), median 23 min among them

The work behind them was usually right (most are «partial», not «bad»); the wait was the failure. One session answers
the whole group, so a message waits for that session's turn, and the Claude answerer's words reach him only when it
posts. Examples: **1298** «תדווח באג חמור» — first line after 27.6 h; **3125** — 83 min while the answerer sat on a
Claude approval prompt for about 7 h (DGO-2609); **2727** — 71 min on a bug about promising «until 20:00»; **3839**
«/sonnet היי» — 116 min.
**Best:** a first line within a second on every door, that answers or says what comes next, then the work.
**Improvement:** the opening quick.py gives «/ds» routes (median 2.5 s) for every door, Claude included; and one
session per message (the route's model) instead of one queue for the group.

### 2. The provider or the door fails, and he gets silence or a raw error — 78 requests (10%)

DeepSeek's balance ran out (402), Claude's weekly limit («You've hit your weekly limit», in English, **4063**, **4072**),
Gemini died on tool calls, the door refused for minutes (**1927** «תעשה את זה עכשו» — 502, never answered), an opening
stopped after one word and was never finished (**2839** «אני», **2896** «אבד»), and the relay delivered a message 31.8 h
late (**1269**).
**Best:** one Hebrew line within seconds that says what failed and what happens now, and the request carried on by the
model he names; a cut opening is completed or replaced, never left as a stub.
**Improvement:** a provider that refuses is said in Hebrew and dropped from the route at once (dropped.py does the
second half today); the opening and the session share one stream, so a stub cannot outlive its session.

### 3. Promised or «done» without delivery, or done on the wrong thing — 118 requests (15%)

`promise_no_delivery` 31, `claimed_unverified` 25, `misread_request` 20, `asked_instead_of_doing` 18, `wrong_context`
14, `ignored_media` 10. **1759** (Exampleu, «חמור מאוד») —
«it goes first in line», and nobody took it; **3045** and **3174** — «קדימה» read as another command twice; **3741** —
asked to restore the site's front, it checked another site; **3335** «מאיפה הגעת למקור הזה?» — answered 23.6 h later,
and another question; 66 files never opened.
**Best:** what he points at (the message he replies to, the photo, the item) is read first; a promise is a desk record
with a time, kept or said to be late; «done» comes with what he can open.
**Improvement:** the brief puts his reply's subject and his file first and refuses an answer before the file is
opened; the desk's sweep reports every unkept promise to him by its time.

## What this v1 does not show

- The month's first five days: only 7 requests survive from 2026-11-13 → 11-18 (the desk prunes closed records after 14
  days, the group's store starts at msg 1305). A Claude Code session on the HP's Windows side is not read.
- 43 requests have no session: 22 the relay answered itself (`/model`, `/dgo help`), 20 from 2026-11-26.
- «No reply linked» (69) is an upper bound on unanswered: a reply posted by a command whose words the log cut is not
  matched.
- The judged keys are one reader per row, not checked row by row by a second; the measured counts are the office's
  records, re-derived by `build.py` on every run.
