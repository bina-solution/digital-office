---
id: dashboard.computers
title: The control centre — every computer of every DGO with its dot, and the count of work items
title_he: מרכז הבקרה — כל המחשבים והעבודה
when:
  - מה מצב מרכז הבקרה
  - אילו מחשבים דולקים
  - כל המחשבים של הלשכות
  - איזה מחשב למעלה
  - dashboard computers
  - which computers are up
inputs: {}
reaches_people: false
link: false
check: 'the age of the snapshot, one line per computer with up, down or unknown and its reason, then the work items done, started and the owner''s'
---
1. `./dgo dashboard computers` — read only.
2. `snapshot: Ns old` is the age of what follows. Say it; a snapshot minutes old is not now.
3. One line per computer: `up`, `down` or `unknown`, its name, and after the dash the reason as written.
4. `unknown` is not `down`. It means the map of the links was not read in this round: say that it is not known, never that the computer is off.
5. `items:` gives done of total, started, and the owner's. Numbers as they are.
6. A line starting `!` names a part that did not answer (for example `! map: timed out`). Say which part, and that the lines it feeds may be stale.
7. This only reads. What runs on which DGO, and what is out of place: the operative `computers.herd`.
