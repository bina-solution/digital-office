# search — «חיפוש», one search over everything the DGO's apps give it

What it is FOR: finding something without knowing which app holds it. One box (and one verb) searches every app
that gives the search: files («קבצים»), issued and incoming documents («מסמכים»), tasks and meetings (Plane's work
items; a meeting is a MEET item), the calendar («יומן»), entities («ישויות») and automations (n8n's workflows).
**Search here FIRST** when someone asks «איפה…», «מה היה עם…», «תמצא לי…», a name, a number or a word — before
reading each app on its own. Then open the record in its own app for the whole of it.

## How to drive it
- `./dgo search find חשבונית חשמל` — the best 20, every app at once; `--app drive` (or `project-pln`, `calendar`,
  `documents`, `entities`, `n8n`) keeps one app; `-n 50` more; `--json` for the fields
  (`results[{app, source, id, title, snippet, at, link}]`, `by_app`, `total`, `took_ms`; an app in `capped` has
  1000 or more — «1000+»).
- `./dgo search sources` — what each app gives, how many records, when it was read, and a source's error in words.
- `./dgo search reindex [<app>[/<source>]]` — read again now (it reads by itself: on its clock and right after the
  app announces a change on its stream, so this is for «I just changed it and want it found now»).
- `./dgo search flow` — what the index did, live.

In «סקיי סיטי» its floor is a reading room (`server/world.py`, the app's `/.well-known/world.json`, DGO-4674).

## How it matches (Hebrew, as «מסמכים» does)
Niqqud and ׳ ״ are ignored, final letters are their plain ones, and a word is found with or without ו/ה/ב/כ/ל/מ/ש in
front: «בחשבונית» finds «חשבונית», «מעמ» finds «מע״מ». A query word matches the START of a word («חשבון» finds
«חשבונות»), every word of the query must be there, and digits are found anywhere in a number («00031»). Two letters
at least; eight words at most, two of them one character long — a phone number is one word («0521234567»). Not found is not «does not exist»: look at `sources` — a source that failed keeps its last good rows and
says so, and an app that gives nothing is not searched at all.

## A result's link
`link` is the console's address of the record (`#/m/<app>/<route>`): give the person
`https://console.<domain>/#/m/…` on the hub's console, or open it. On another DGO's console the search writes the
tile's name there itself (`<app>.<this DGO>`).

## Who sees what
Through the CLI you are the DGO's operator and see every source — so before you tell a person what you found, give
them only what their place lets them see: `office` sources are everyone's, `admins` sources (calendar, entities,
automations, tasks, meetings) only an admin's. On the screen, each person already sees only theirs.

## An app that should be searchable
It is declared in THAT app, never here: `apps/<app>/search.json` (`search-source.v1`: the URL of a read of its own,
the path to the list, `fields` templates, `link`, `audience`, `every`) and in its `app.json`
`contributes.volumes.search: ["./apps/<app>/search.json:/sources/<app>.json:ro"]` (+ `contributes.env.search` for a
token its door asks). The contract is in `apps/search/server/core.py`'s docstring; `dgo apps up search` (or a
restart of the search container) reads a new declaration.
