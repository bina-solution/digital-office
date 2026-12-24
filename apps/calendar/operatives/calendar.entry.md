---
id: calendar.entry
title: Put something in the calendar — an entry, a reminder, or work Azaria does at its time
title_he: אירוע ביומן
when:
  - תרשמי ביומן
  - תוסיפי ליומן
  - קבעי פגישה ביומן
  - תזכירי לי
  - תעשי את זה כל בוקר
  - מה יש היום ביומן
  - add to the calendar
inputs: {title: "what it is", at: "when: 2026-12-28T10:00, or tomorrow 08:00", brief: "what to do then, when the DGO is to do something — or nothing"}
reaches_people: false
link: false
check: 'the entry’s id, its next time as the command printed it, and, when it wakes somebody, whom'
---
1. Asked what there is: `./dgo calendar today`, `./dgo calendar week` or `./dgo calendar list <from> <to>` — answer with its lines.
2. A thing that happens: `./dgo calendar add <title> --at <time> [--until <time>] [--place …] [--repeat daily|weekly|weekdays|monthly|yearly]`. No hour was given and it is a whole day: `--all-day` and the day.
3. A reminder: the same with `--remind --brief "<what it says>"`. Work that is yours at that time: `--azaria --brief "<what to do, whole: you will read only this>"`.
4. Read the printed entry: its `next` is the time that was asked for. When it is not, `./dgo calendar change <id> --at …`.
5. Say what was put in, for when, and, when it wakes you, that you do it then by yourself. A refusal is said in its own words.
