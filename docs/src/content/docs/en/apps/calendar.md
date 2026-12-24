---
title: Calendar
description: "calendar: what happens and when, with the Hebrew date, Shabbat and the holidays. An entry can wake Azaria at its time, and her answer is kept on it."
---

## What it is

`calendar` is the DGO's calendar. It holds meetings and special days, like any calendar, and also what the DGO does by itself: an entry that wakes [Azaria](/en/apps/azaria) at its time, with what you wrote for her to do.

It is off on a new install. It is open to the DGO's admins.

## The screen

The «Calendar» tile opens the month. Each day shows its number, its Hebrew day and its holiday. Below the month, or beside it on a wide screen, is what happens from the day you chose onwards. The start and end of Shabbat appear by themselves, by the DGO's own clock.

«New» opens an entry: a name, when it starts and ends, and whether it repeats (every day, Sunday to Thursday, every week, month or year, or every Shabbat). You can take one day out of a repeating entry and leave the rest.

## What the DGO does at that time

| Choice | What happens |
|---|---|
| Nothing | The entry is only written down |
| Sends a reminder | A notice in «Notifications» |
| Wakes Azaria | A new conversation of Azaria opens with what you wrote. Her answer is kept on the entry |
| Wakes Claude | The same, in the DGO's Claude Desktop |
| Starts the Shabbat protocol | The DGO starts its Shabbat run |

- **Once for each time.** Even if the DGO restarts in the middle, an entry never wakes twice. When it is not known whether the start went in, the entry is marked «To check» and is not sent again.
- **The DGO was off:** up to three hours after its time an entry runs late. After that it is marked «Missed», and the DGO says so.
- **The model:** an entry that wakes Azaria or Claude can name the model of its conversation. With none, it opens on the DGO's own model.
- **«Run now»** runs an entry at once and leaves its own time as it is.
- **Permissions stay the same.** An entry gives Azaria nothing she does not have in an ordinary conversation.

## From the command line

| Command | What it does |
|---|---|
| `./dgo calendar today` · `week` | What happens today, and in the next seven days |
| `./dgo calendar add Meeting --at 2026-12-28T10:00 --until 11:00` | A new entry |
| `./dgo calendar add Summary --at "tomorrow 08:00" --repeat weekdays --azaria --brief "Sum up the mail"` | Wakes Azaria at 08:00, Sunday to Thursday |
| `./dgo calendar show <id>` | One entry: its next times, and what came of each wake |
| `./dgo calendar wake <id>` | Run it now |
| `./dgo calendar cancel <id>` | Delete it. `--on 2026-12-28` takes out that day only |

There is no connection to Google's calendar or the phone's yet.
