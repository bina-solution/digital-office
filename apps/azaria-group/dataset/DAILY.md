# The daily run — the dataset grows and is read every day (DGO-3282)

The owner, msg 4614: «צריך לבנות את הדאטה סט הזה להוסיף ולנתח אותו כל הזמן ולהציע שיפורים». A scheduled Claude
Desktop task («דאטה-סט הבקשות — יומי», every day at 06:40 Israel time) runs this file; a person can run it the same
way. It works in the office's checkout, `/home/owner/MyDGO`, and keeps AGENTS.md's non-negotiables. It changes
nothing in the office: it reads the records, writes its own folder, the drive's copy and one comment.

```bash
cd /home/owner/MyDGO
W=data/owner-requests        # the run's own folder: the index, facts, judgments, the rows (git-ignores data/*/)
B=apps/azaria-group/dataset/build.py
```

1. **Room.** `python3 -c "import json;print(json.load(open('data/power/host.json'))['c_free']//2**30)"` — under 2
   (GiB on the HP's C:) stop here, and say so in step 6. The run writes ~20 MB; the session logs are streamed.
2. **Facts.** `python3 $B facts --work $W` — the last 30 days re-derived from the desk, redis and the session logs
   (1–5 min; an unchanged log is read from the index).
3. **What to judge.** `python3 $B batches --new --work $W` — the requests no judge has read and that are at least
   12 h old (one still in flight is not judged), as `$W/batches/new-<stamp>-NN.jsonl`, ≤ 80 rows each; an earlier
   day's batches are removed (their rows are judged, or cut again here). Its log line names the stamp. No rows: go to 5.
4. **Judge** each batch of THAT stamp into `$W/judged/<the same name>` by `RUBRIC.md`: one JSON line per row, the same
   messages in the same order, the keys `msg, context_given, context_found, did, best, verdict, pattern` and nothing
   else. One batch: judge it yourself. Several: one sub-agent each (read-only, the rubric, its batch path, its output
   path), at the same time. Then `python3 $B check --work $W`: a file whose messages, keys or values are wrong is moved
   to `$W/rejected/` (its rows are cut again tomorrow) and the command exits 1 — say which in step 6.
5. **Merge.** `python3 $B merge --work $W > $W/counts.json` — the rows grow: a request the records no longer hold keeps
   its row, and a judged row keeps the facts it was judged on. Only when it exited 0, the drive's copy, replaced:
   `./dgo drive put $W/requests.jsonl.gz "/עזריה/דאטה-סט הבקשות/latest/" --replace` and the same for
   `$W/owner-requests.csv` (a local file, then the drive's folder). Check the upload:
   `./dgo drive get "/עזריה/דאטה-סט הבקשות/latest/requests.jsonl.gz" | sha256sum` equals `sha256sum < $W/requests.jsonl.gz`.
6. **Say it on the item.** `python3 $B stats --work $W --report --days 1` — the measures of the requests settled since
   the last report (a late, skipped or failed day is counted once), and it records this report's end. Write ONE
   comment with the file tool to `$W/comment.md` and post it: `./dgo project-pln tasks comment DGO-3282 --comment
   @$W/comment.md` (a file: a `$`, a backtick or a Hebrew quote in it never meets a shell). It says: the window (from →
   to), requests, first reply in his buckets (<0.3 s / <1 s / ≥1 s / none) and its median, median commands and how
   many ≥ 30, context given / reached, the verdicts, the top pattern, the rows that went bad or unanswered (their msg
   numbers), the dataset's total rows, and ONE improvement read off the window's worst row: what failed, by which
   mechanism, and the change that would have prevented it (a file or an item the office has). Every number from the
   commands' output, none from memory. A step that failed: the comment says which, with its error word for word, and
   what still ran.

Never: a commit of any kind, a message in the group (the owner hears of it from the item, or when he asks), a change
to an app or to the office, anything under `context/private`. The rows are his conversation: they live in the drive
(README.md, G92). ANALYSIS.md, the month's reading, is renewed outside this run.
