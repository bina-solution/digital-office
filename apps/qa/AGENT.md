# «אבטחת איכות» — every check of this DGO

One place that finds, runs and shows every quality check: the core's, the rules every app is held to, and each app's own.
**The checks are not here.** Every app keeps its own beside its code, and the engine finds them by where they sit.

- `./dgo qa list [<app>]` — what there is, with each check's last result. It looks for every check again, which takes
  a busy machine minutes. `./dgo qa list --kept` answers at once: the last count, with every result since (what the
  screen draws), and its look asks the runner for a new count. A program that reads qa every hour reads it this way
- `./dgo qa run <app>` · `run <app>/<check>` · `run --changed` · `run --screens` · `run --all` — run; `./dgo qa stop`
  ends it after the check it is on
- `./dgo qa ask <app>|<check> …` — leave them for the runner beside the screen, as the screen's button does, and do not
  wait: what a program asks for (the board of Azaria asks for its checks' daily run this way)
- `./dgo qa report` — count and measure again, running nothing
- `./dgo qa passed` — did the commit checked out here pass: exit 0 and its whole sha, else what holds it up. It is the word
  the staging DGO gives before a commit is said to have passed in a repository

Results: `ok` passed · `bad` failed · `none` **could not run here** (the app's image is not on this machine, or the check
needs a live service). `none` is never a pass: say it as it is.

## An app's own checks: `<app>/qa/qa.json`

```json
{ "also": ["scripts/shabbat.py"],
  "checks": [{ "id": "wakes", "run": "tests/test_wake.py", "kind": "code", "when": "change",
               "he": "אירוע מעיר את עזריה בזמן, פעם אחת בלבד", "en": "An entry wakes Azaria on time, once only" }] }
```

- `run` and `he` are the whole of a line; `id` gives it a short name to run by (else it goes by its file), and `en`
  unsaid is the test's own first sentence.
- `he` says **what must be true**, in one sentence a person reads; never the name of a file.
- `run` is a file inside the app: one of its tests, or a script that exits 0 when it is true.
- `kind`: `code` (unsaid) · `screen` · `flow`. `when`: `change` (unsaid) · `night` · `release`.
- `also`: what outside the app its checks read. A change there makes them due again, and they run with the whole
  checkout beside them.
- The core keeps its lists the same way: `scripts/refactor/qa/qa.json` for the rules, `platform/qa/`, `scripts/qa/`.
- A test file with no line here still runs and still shows, under its own name.

A fault that came back once becomes a check of the app it was in: write the test beside the app, add its line, run
`./dgo qa run <app>`.

## The screens

An app that streams a live desktop (Selkies, VNC) has no such check, and is never opened by the camera: the desktop takes
the size of whoever looks at it, under the hands of whoever works there.

Every app that is on and opens inside the console has one more check, `<app>/screen`, that nobody writes: its main screen
opens on a phone and on a desktop. One browser (`shoot.py`, in the DGO's one browser image) signs in through this DGO's
own one-time link and shoots them one after another, last in the run; about 15 seconds a screen.

- **Failed** is a screen that did not draw in 45 seconds, an app that gave the console no screen («היישום לא ענה»), a console
  that did not open, or a raw value on the screen (`undefined`, `NaN`, `[object Object]`). Where the value belongs there (a
  message that says «undefined»), a person says «זה נכון» and it passes until the words around it change. A screen that failed on
  a machine loaded beyond twice its cores «could not run here»: that is no verdict. An app that is off is never started.
- **Changed** is no failure: the app's own files are not the ones that drew the picture it is held to, and more of it moved than
  half a percent and than this screen moves by itself (live numbers, a camera's picture: measured between shots of the same
  code; on the HP 20 of 75 pictures moved with nothing deployed). A person looks at the two (`screen/<check>` in the app) and
  says «זה נכון», and the new one is what the next are held to. While the code is the same, each picture replaces the last.
- The pictures stay in `data/qa/screens/`, on this DGO alone, readable by its owner and root. They show what an
  administrator sees, real data included: never send one out of the DGO without looking at it.
- No browser image here, no memory for it (900 MB) or no sign-in link: the screens «could not run here», and say why.

## What runs by itself

Off until somebody turns it on in the screen (or `data/qa/auto.json`): after every change (only what changed), and every
night (the full set). A full set is an hour of a machine's work: a loaded DGO leaves it off, the staging one runs it.
