# The owner's requests — a dataset (DGO-3282)

One row per message the owner wrote in the office's group, for the last 30 days: what he asked, which door and model
took it, how long until the first answer appeared under it, how many commands the agent ran, whether the agent was
given and reached the right context, what it actually did, and what the best handling would have been. It is the
ground for improving Azaria and, later, for training Azaria's own model (the owner, msg 4614, 2026-12-12).

- **The rows are in the office's drive, not here**: «מנהל» › `/עזריה/דאטה-סט הבקשות/v1 2026-12-13/` —
  `requests.jsonl.gz` (one JSON object a line, gzip: `zcat`, `gzip.open`; v1, 781 requests, 2026-11-13 → 2026-12-13),
  `owner-requests-v1.csv` (the key columns, for a spreadsheet) and this `ANALYSIS.md`; also on DGO-3282. They are his
  words and excerpts of the agents' transcripts — a conversation, which the office keeps in its own store and never in
  the tree (G92, tracked-secret-lint: DGO-1792 found a client's chat exports committed).
- **Every day** the dataset grows and is read again (`DAILY.md`, a scheduled Claude Desktop task at 06:40 Israel time):
  new requests are judged once they settled (12 h), the rows are merged — a request the records no longer hold keeps
  its row — and replaced in the drive's `/עזריה/דאטה-סט הבקשות/latest/`, and the day's measures with one improvement go
  on DGO-3282. Its working folder is `data/owner-requests/` (never committed).
- `ANALYSIS.md` — the counts and the worst patterns, with the measures that found them.
- `RUBRIC.md` — how a row is judged (the six judged keys and their values).
- `build.py` — rebuilds it: `facts` (from the office's records) → `batches` (for judging; `--new`: the unjudged,
  settled ones) → `check` (each judged batch against its batch) → `merge` (the rows, growing, and their CSV; a judged
  row keeps the facts it was judged on, the judgment written last wins) → `stats` (a window's measures; `--report`:
  since the last report).

## Rebuild

```bash
W=$(mktemp -d)                                         # the index, facts and judging batches (~20 MB)
python3 apps/azaria-group/dataset/build.py facts --work $W        # ~5 min: streams ~840 session logs
python3 apps/azaria-group/dataset/build.py batches --work $W      # → $W/batches/NN.jsonl
# a reader judges each batch by RUBRIC.md into $W/judged/NN.jsonl (one line per row: msg + the six keys)
python3 apps/azaria-group/dataset/build.py merge --work $W        # → $W/requests.jsonl.gz, and prints the counts
./dgo drive put $W/requests.jsonl.gz "/עזריה/דאטה-סט הבקשות/v2 <date>/"   # a local file, then the drive's folder
```

It reads the desk (`./dgo telegram desk list --all --json`), redis (`dgo:desk:msgs:<chat>`, `dgo:desk:route-*`), the
bina-ds session logs (streamed from `bina-ds-hp`) and the Claude Desktop transcripts (`~/.claude/projects`). It writes
nothing but `--work` (or `--out`). Re-running on an unchanged log reads it from the index in `--work`.

## A row

| key | what |
|---|---|
| `msg`, `at`, `text`, `edited_to`, `reply_to`, `reply_to_text`, `media` | his message as he sent it (a token or password shape is replaced, `scrub()`) |
| `source`, `at_precision` | where the row came from: `desk` (684), `group-store` (90: the desk pruned it), `session` (7: only a session's log still has it, its time to the minute) |
| `door`, `model` | `route:<model>` (he chose it: «/ds», «@opus», the group's model — by the route's record, or, once that expired after 7 days, by the session's own brief) or `answerer:<model>` (the group's standing session) |
| `latency_s`, `bucket`, `bucket_fine`, `first_answer` | seconds from the relay's receipt of his message to the first reply he saw: the earliest of the bot messages the desk or the route linked to it, and of the bot messages posted while a session handed his message was working that carry that session's words (`by: text-match`; a session handed a backlog only by `say-group --for <msg>`). `bucket` is his three: `<0.3s`, `<1s`, `>=1s` (+ `none`: no reply linked, `unknown`); `first_answer.kind`: `opening` (a route's first words, quick.py), `session` (the session's own answer), `other` (a relay line, another session's reply) |
| `commands_n`, `commands_all_sessions`, `lanes_n`, `work_s` | tool calls in the session that took it, until the next message it was handed (the harness's own notes do not end it); all sessions that touched it, desk lanes included |
| `session` | that session: store, id, model, the brief's context (`brief_has`), its first 60 tool calls (second, tool, argument cut at 220) and its texts |
| `signals`, `signals_any` | what that session's commands show, read whole: read the item, the desk, the file, the docs; opened an item; committed; docker; the browser — and the same over every session handed it |
| `desk` | the request's end: state, items, proof, promises (unkept), reopened, why dropped |
| `judged` | `context_given`, `context_found`, `did`, `best`, `verdict`, `pattern` (RUBRIC.md) |

## What it cannot see (v1)

- **Before 2026-11-18 13:11Z** (msg 1305) the group's store has nothing and the desk only what stayed open: 7 of the
  month's first five days survive, from session logs. A Claude Code session on the HP's Windows side is not read.
- **43 rows have no session**: 22 were answered by the relay itself (a bare «@opus» with no words, `/model`,
  `/dgo help`), 20 are 2026-11-26 messages whose session is not on this machine, 1 of 2026-11-27.
- **A UUID inside a text is redacted** with the keys (a key can have that shape); the row's own `session` keeps the id.
- **Telegram's own time is whole seconds**: the latency starts at the relay's receipt (ms), which is what the office
  can act on; the reaction 👀 is not timestamped anywhere and is not counted as an answer.
- **The judged keys are a reader's**, from the facts in the row (RUBRIC.md), one pass, not checked by a second reader
  row by row; ANALYSIS.md says which counts are measured and which are judged.
